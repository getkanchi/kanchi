import threading
import time
from datetime import UTC, datetime

from prometheus_client import Counter, Gauge, Histogram

from constants import COMPLETED_EVENT_TYPES, EventType
from models import TaskEvent, WorkerEvent


def _timestamp(dt: datetime | None) -> float:
    """Convert datetime to UTC timestamp."""
    if dt is None:
        return datetime.now(UTC).timestamp()
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.timestamp()


# Received/started times are kept until the task finishes; a task that never sends a
# terminal event (lost worker, purged queue) is forgotten after this long.
_TRACKING_MAX_AGE_SECONDS = 24 * 3600
_TRACKING_MAX_ENTRIES = 200_000


def _remove_series(metric, *labelvalues: str) -> None:
    try:
        metric.remove(*labelvalues)
    except KeyError:
        pass


def _safe_task_name(task_name: str | None) -> str:
    return task_name or "unknown"


def _safe_worker(worker: str | None) -> str:
    return worker or "unknown"


class MetricsCollector:
    def __init__(self):
        self.task_events_total = Counter(
            "kanchi_task_events_total",
            "Count of task-related events observed by Kanchi from the Celery broker.",
            ["task_name", "event_type", "worker"],
        )
        self.task_queue_wait_seconds = Gauge(
            "kanchi_task_queue_wait_seconds",
            "Time a task spent queued at a worker before execution began.",
            ["task_name", "worker"],
        )
        self.worker_prefetch_count = Gauge(
            "kanchi_worker_prefetch_count",
            "Number of tasks currently prefetched (reserved) by a worker.",
            ["task_name", "worker"],
        )
        # Labelled by task only: one series set per task name. A worker label multiplied
        # the series by every pod name ever seen (260k series in a modest test).
        self.task_execution_duration_seconds = Histogram(
            "kanchi_task_execution_duration_seconds",
            "Duration of actual task execution.",
            ["task_name"],
        )
        self.worker_status = Gauge(
            "kanchi_worker_status",
            "Worker availability flag (1 = online, 0 = offline).",
            ["worker"],
        )
        self.worker_active_tasks = Gauge(
            "kanchi_worker_active_tasks",
            "Count of tasks currently being processed by a given worker.",
            ["worker"],
        )

        # task_id -> event time, in insertion order. Entries of tasks that never send a
        # terminal event are dropped after _TRACKING_MAX_AGE_SECONDS.
        self._received_at: dict[str, float] = {}
        self._started_at: dict[str, float] = {}
        self._prefetched_counts: dict[tuple[str, str], int] = {}
        self._active_counts: dict[str, int] = {}
        # worker -> task names it has (task_name, worker) gauge series for.
        self._worker_task_names: dict[str, set[str]] = {}
        self._lock = threading.Lock()

    def record_task_event(self, task_event: TaskEvent):
        """Update metrics based on a task event."""
        task_name = _safe_task_name(task_event.task_name)
        worker = _safe_worker(task_event.hostname or task_event.worker_name)
        ts = _timestamp(task_event.timestamp)

        self.task_events_total.labels(
            task_name=task_name,
            event_type=task_event.event_type,
            worker=worker,
        ).inc()

        if task_event.event_type == EventType.TASK_RECEIVED.value:
            self._track_received(task_event.task_id, ts)
            self._update_prefetch(task_name, worker, delta=1)
            return

        if task_event.event_type == EventType.TASK_STARTED.value:
            self._record_queue_wait(task_event.task_id, task_name, worker, ts)
            self._track_started(task_event.task_id, ts)
            self._update_prefetch(task_name, worker, delta=-1)
            self._update_active(worker, delta=1)
            return

        if task_event.event_type in COMPLETED_EVENT_TYPES or (
            task_event.event_type == EventType.TASK_RETRIED.value
        ):
            with self._lock:
                # task-started already moved a started task from prefetched to active.
                was_prefetched = task_event.task_id in self._received_at
                was_started = task_event.task_id in self._started_at
            self._record_execution_duration(task_event, task_name, worker, ts)
            if was_started:
                self._update_active(worker, delta=-1)
            if was_prefetched:
                self._update_prefetch(task_name, worker, delta=-1)
            self._clear_tracking(task_event.task_id)

    def record_worker_event(self, worker_event: WorkerEvent):
        """Update metrics based on a worker event."""
        worker = _safe_worker(worker_event.hostname)
        is_offline = worker_event.event_type == EventType.WORKER_OFFLINE.value

        self.worker_status.labels(worker=worker).set(0 if is_offline else 1)

        if worker_event.active is not None:
            self._set_active(worker, max(worker_event.active, 0))

        if is_offline:
            self._set_active(worker, 0)
            self._reset_prefetch_for_worker(worker)

    def _record_queue_wait(self, task_id: str, task_name: str, worker: str, started_ts: float):
        with self._lock:
            received_ts = self._received_at.pop(task_id, None)

        if received_ts is None:
            return

        wait_seconds = max(0.0, started_ts - received_ts)
        self._note_worker_task(worker, task_name)
        self.task_queue_wait_seconds.labels(
            task_name=task_name,
            worker=worker,
        ).set(wait_seconds)

    def _record_execution_duration(
        self, task_event: TaskEvent, task_name: str, worker: str, ts: float
    ):
        duration = task_event.runtime
        start_ts = None

        with self._lock:
            start_ts = self._started_at.pop(task_event.task_id, None)

        if duration is None and start_ts is not None:
            duration = ts - start_ts

        if duration is None:
            return

        self.task_execution_duration_seconds.labels(task_name=task_name).observe(max(0.0, duration))

    def _track_received(self, task_id: str, ts: float):
        self._remember(self._received_at, task_id, ts)

    def _track_started(self, task_id: str, ts: float):
        self._remember(self._started_at, task_id, ts)

    def _remember(self, store: dict[str, float], task_id: str, ts: float):
        """Record ``ts`` for ``task_id`` and drop entries that are too old or too many."""
        cutoff = time.time() - _TRACKING_MAX_AGE_SECONDS
        with self._lock:
            store.pop(task_id, None)
            store[task_id] = ts
            # Oldest first (insertion order), so this stops at the first entry to keep.
            while store:
                oldest = next(iter(store))
                if store[oldest] >= cutoff and len(store) <= _TRACKING_MAX_ENTRIES:
                    break
                del store[oldest]

    def _note_worker_task(self, worker: str, task_name: str):
        with self._lock:
            self._worker_task_names.setdefault(worker, set()).add(task_name)

    def forget_worker(self, worker: str):
        """Remove every series labelled with a worker that is gone for good."""
        worker = _safe_worker(worker)
        with self._lock:
            task_names = self._worker_task_names.pop(worker, set())
            for key in [key for key in self._prefetched_counts if key[1] == worker]:
                self._prefetched_counts.pop(key, None)
            self._active_counts.pop(worker, None)

        for task_name in task_names:
            for gauge in (self.worker_prefetch_count, self.task_queue_wait_seconds):
                _remove_series(gauge, task_name, worker)
        for gauge in (self.worker_status, self.worker_active_tasks):
            _remove_series(gauge, worker)

    def _clear_tracking(self, task_id: str):
        with self._lock:
            self._received_at.pop(task_id, None)
            self._started_at.pop(task_id, None)

    def _update_prefetch(self, task_name: str, worker: str, delta: int):
        key = (task_name, worker)
        with self._lock:
            current = self._prefetched_counts.get(key, 0)
            new_value = max(0, current + delta)

            if new_value == 0:
                self._prefetched_counts.pop(key, None)
            else:
                self._prefetched_counts[key] = new_value
            self._worker_task_names.setdefault(worker, set()).add(task_name)

        self.worker_prefetch_count.labels(
            task_name=task_name,
            worker=worker,
        ).set(new_value)

    def _reset_prefetch_for_worker(self, worker: str):
        with self._lock:
            keys = [key for key in self._prefetched_counts if key[1] == worker]
            for key in keys:
                self._prefetched_counts.pop(key, None)
                self.worker_prefetch_count.labels(
                    task_name=key[0],
                    worker=worker,
                ).set(0)

    def _update_active(self, worker: str, delta: int):
        with self._lock:
            current = self._active_counts.get(worker, 0)
            new_value = max(0, current + delta)

            if new_value == 0:
                self._active_counts.pop(worker, None)
            else:
                self._active_counts[worker] = new_value

        self.worker_active_tasks.labels(worker=worker).set(new_value)

    def _set_active(self, worker: str, value: int):
        with self._lock:
            if value <= 0:
                self._active_counts.pop(worker, None)
            else:
                self._active_counts[worker] = value

        self.worker_active_tasks.labels(worker=worker).set(max(0, value))


class IngestMetrics:
    """How the path from the broker to the database is doing."""

    def __init__(self):
        self.queue_depth = Gauge(
            "kanchi_ingest_queue_depth",
            "Events received from the broker and not yet written to the database.",
        )
        self.queue_capacity = Gauge(
            "kanchi_ingest_queue_capacity",
            "Most events the ingest queue holds before the receiver waits or drops.",
        )
        self.batch_size = Histogram(
            "kanchi_ingest_batch_size",
            "Events written per database transaction.",
            buckets=(1, 5, 10, 25, 50, 100, 250, 500, 1000, 2500),
        )
        self.commit_duration_seconds = Histogram(
            "kanchi_ingest_commit_duration_seconds",
            "Time to write and commit one batch.",
            buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30),
        )
        self.lag_seconds = Gauge(
            "kanchi_ingest_lag_seconds",
            "At the last commit: now minus the event time of the oldest event committed.",
        )
        self.lag_histogram_seconds = Histogram(
            "kanchi_ingest_event_lag_seconds",
            "Per batch: commit time minus the event time of its oldest event.",
            buckets=(0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60, 300, 900),
        )
        self.events_written_total = Counter(
            "kanchi_ingest_events_written_total",
            "Events committed to the database.",
        )
        self.events_dropped_total = Counter(
            "kanchi_ingest_events_dropped_total",
            "Events received from the broker and never written, by reason.",
            ["reason"],
        )
        self.duplicate_events_total = Counter(
            "kanchi_ingest_duplicate_events_total",
            "Task events delivered twice and written once.",
        )
        self.clock_fallback_total = Counter(
            "kanchi_ingest_clock_fallback_total",
            "Events whose own timestamp was missing or not believable, so Kanchi's receive "
            "time was used, by reason (missing, ahead, behind).",
            ["reason"],
        )
        self.receiver_reconnects_total = Counter(
            "kanchi_ingest_receiver_reconnects_total",
            "Times the event receiver reconnected to the broker.",
        )
        self.receiver_blocked = Gauge(
            "kanchi_ingest_receiver_blocked",
            "1 while the receiver waits for room in the ingest queue (backpressure).",
        )
        self.leader = Gauge(
            "kanchi_ingest_leader",
            "1 while this process holds the ingest lock and consumes events.",
        )
        self.oldest_wait_seconds = Gauge(
            "kanchi_ingest_oldest_wait_seconds",
            "How long the oldest event in the ingest queue has waited to be written; 0 when "
            "the queue is empty. Above KANCHI_HEALTH_MAX_LAG_SECONDS /api/health reports "
            "degraded. Unlike kanchi_ingest_lag_seconds it grows while nothing commits.",
        )
        self.broker_connected = Gauge(
            "kanchi_broker_connected",
            "1 while this process's event receiver runs and is attached to the broker, the "
            "rule /api/health uses. 0 while connecting or reconnecting, when the broker is "
            "down, and on a process without the ingest lock (kanchi_ingest_leader 0).",
        )
        for reason in ("queue_full", "write_error", "shutdown", "invalid"):
            self.events_dropped_total.labels(reason=reason)


class QueueMetrics:
    """Queue depth read from the broker (queue_monitor.py).

    Series are labelled by queue name and capped (KANCHI_QUEUE_METRICS_MAX_SERIES).
    """

    def __init__(self):
        self.queue_messages = Gauge(
            "kanchi_queue_messages",
            "Messages waiting in the queue on the broker, not yet delivered to a worker "
            "(Redis: all priority lists; RabbitMQ: ready messages).",
            ["queue"],
        )
        self.queue_unacked_messages = Gauge(
            "kanchi_queue_unacked_messages",
            "Redis only: messages of the queue delivered to a worker and not acknowledged "
            "(prefetched, waiting for their ETA, or running with acks_late).",
            ["queue"],
        )
        self.queue_consumers = Gauge(
            "kanchi_queue_consumers",
            "Consumers of the queue (RabbitMQ: the broker's count; Redis: online workers "
            "that consume it).",
            ["queue"],
        )
        self.queue_oldest_message_age_seconds = Gauge(
            "kanchi_queue_oldest_message_age_seconds",
            "Redis only: age of the oldest waiting message, when Kanchi saw it sent.",
            ["queue"],
        )
        self.queue_series_dropped = Gauge(
            "kanchi_queue_series_dropped",
            "Known queues without series because KANCHI_QUEUE_METRICS_MAX_SERIES is reached.",
        )
        self.queues_needing_attention = Gauge(
            "kanchi_queues_needing_attention",
            "Queues that need attention now (services/queue_health.py: messages wait with no "
            "consumer, a growing backlog, a message older than five minutes, or no such queue "
            "on the broker).",
        )
        self.queue_depth_available = Gauge(
            "kanchi_queue_depth_available",
            "1 while this process reads queue depth from the broker.",
        )


metrics_collector = MetricsCollector()
ingest_metrics = IngestMetrics()
queue_metrics = QueueMetrics()
