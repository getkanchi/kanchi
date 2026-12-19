"""Worker health monitoring for detecting offline workers."""

import logging
import threading
from datetime import UTC, datetime, timedelta

from database import DatabaseManager
from event_handler import EventHandler
from metrics import metrics_collector

logger = logging.getLogger(__name__)

# Celery workers send a heartbeat every ``freq`` seconds (the heartbeat event says how
# often), 2 by default.
DEFAULT_HEARTBEAT_SECONDS = 2.0
# An online worker is "late" once this many heartbeats in a row are missing, and never
# sooner than MIN_LATE_SECONDS; it is marked offline after OFFLINE_AFTER_SECONDS of silence.
LATE_AFTER_MISSED = 3
MIN_LATE_SECONDS = 15.0
OFFLINE_AFTER_SECONDS = 30.0


def heartbeat_interval(freq) -> float:
    """The heartbeat interval a worker announced (``freq``), or Celery's default."""
    return float(freq) if isinstance(freq, int | float) and freq > 0 else DEFAULT_HEARTBEAT_SECONDS


def late_after_seconds(freq) -> float:
    """Seconds of silence after which an online worker's heartbeat is late."""
    return max(MIN_LATE_SECONDS, heartbeat_interval(freq) * LATE_AFTER_MISSED)


def heartbeat_late(worker: dict, now: datetime, receiving: bool) -> bool | None:
    """Whether an online worker's heartbeat is overdue; None when Kanchi cannot tell.

    Not known while Kanchi does not receive events (every worker looks silent then), and
    not asked of a worker that is not online.
    """
    if worker.get("status") != "online" or not receiving:
        return None
    last = worker.get("timestamp")
    if not isinstance(last, datetime):
        return None
    return (now - last).total_seconds() > late_after_seconds(worker.get("freq"))


class WorkerHealthMonitor:
    """Monitors worker health by checking heartbeat timestamps."""

    def __init__(self, monitor_instance, db_manager: DatabaseManager, event_handler: EventHandler):
        self.monitor_instance = monitor_instance
        self.db_manager = db_manager
        self.event_handler = event_handler
        self.running = False
        self.thread = None
        self._wake = threading.Event()

        self.check_interval = 15
        self.worker_timeout = OFFLINE_AFTER_SECONDS
        self.orphan_grace_period = 2
        # Offline workers are dropped from the worker list and the metrics after this long.
        self.offline_worker_retention = timedelta(hours=1)
        # When Kanchi itself stopped consuming events: None while it consumes.
        self._blind_since: datetime | None = None
        # Workers are not judged until this moment, so they can send a heartbeat first.
        self._judge_after: datetime | None = None

    def start(self):
        """Start the health monitor in a background thread."""
        if self.running:
            logger.warning("Worker health monitor already running")
            return

        self.running = True
        self._wake.clear()
        self.thread = threading.Thread(target=self._run_monitor, daemon=True)
        self.thread.start()
        logger.info(
            f"Worker health monitor started (timeout: {self.worker_timeout}s, "
            f"interval: {self.check_interval}s, grace period: {self.orphan_grace_period}s)"
        )

    def stop(self):
        """Stop the health monitor."""
        self.running = False
        self._wake.set()
        if self.thread:
            self.thread.join(timeout=5)
        logger.info("Worker health monitor stopped")

    def _run_monitor(self):
        """Main monitoring loop."""
        while self.running:
            try:
                self._check_worker_health()
            except Exception as e:
                logger.error(f"Error in worker health monitor: {e}", exc_info=True)
            self._wake.wait(self.check_interval)

    def _check_worker_health(self):
        """Check all workers for staleness and mark offline workers."""
        current_time = datetime.now(UTC)
        if not self._can_judge_workers(current_time):
            return
        timeout_threshold = current_time - timedelta(seconds=self.worker_timeout)

        workers = self.monitor_instance.get_workers_info()
        offline_workers = []

        for hostname, worker_data in workers.items():
            last_seen = worker_data.get("timestamp")
            current_status = worker_data.get("status", "unknown")

            if last_seen and isinstance(last_seen, datetime):
                if last_seen < timeout_threshold and current_status == "online":
                    logger.warning(f"Worker {hostname} appears offline (last seen: {last_seen})")

                    self.monitor_instance.mark_worker_offline(hostname, current_time)
                    offline_workers.append(hostname)
                    self.event_handler.handle_worker_lost(hostname, current_time)

        if offline_workers:
            logger.info(f"Marked {len(offline_workers)} workers as offline: {offline_workers}")

        self._prune_gone_workers(current_time)

    def _can_judge_workers(self, current_time: datetime) -> bool:
        """Whether missing heartbeats say something about the workers.

        While Kanchi is not consuming events (broker down, reconnecting, another process
        holds the ingest lock), or its receiver waits for a full ingest queue so heartbeats
        stay on the broker, every worker looks silent. Declaring them offline then would
        orphan running tasks and fire workflows for an outage that is Kanchi's own. After
        receiving resumes, workers get one timeout to be heard.
        """
        if not (self.monitor_instance.is_consuming() and self.monitor_instance.is_receiving()):
            if self._blind_since is None:
                self._blind_since = current_time
                logger.warning("Not consuming broker events; worker health checks are paused")
            return False
        if self._blind_since is not None:
            self._blind_since = None
            self._judge_after = current_time + timedelta(seconds=self.worker_timeout)
            logger.info("Consuming broker events again; worker health checks resume shortly")
        if self._judge_after is not None:
            if current_time < self._judge_after:
                return False
            self._judge_after = None
        return True

    def _prune_gone_workers(self, current_time: datetime):
        removed = self.monitor_instance.prune_offline_workers(
            current_time - self.offline_worker_retention
        )
        for hostname in removed:
            metrics_collector.forget_worker(hostname)
        if removed:
            logger.info(f"Forgot {len(removed)} workers offline for over an hour: {removed}")
