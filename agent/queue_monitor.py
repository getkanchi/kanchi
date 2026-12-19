"""Polls the broker for queue depth and asks workers which queues they consume.

Runs on its own thread, and only in the process that ingests events (the holder of the
ingest lock, see ingest_supervisor.py): two processes polling would double the load on the
broker for nothing. A standby process reports that it does not know.

Each round (``KANCHI_QUEUE_POLL_SECONDS``, default 10):

1. Ask workers that came online, that were never asked, or whose answer is older than
   ``KANCHI_QUEUE_INSPECT_SECONDS`` which queues they consume (one ``inspect`` broadcast to
   just those workers, with a timeout). On Redis, also list the queues the broker has
   bindings for, at the same interval.
2. Read every known queue's depth from the broker (services/broker_queues.py says what the
   numbers mean on each transport).
3. Keep the reading in each queue's history and publish Prometheus gauges. The API serves
   what the last round read (api/queue_routes.py); the browser asks again each round.

The broker connection is Kanchi's own (not the event receiver's), opened with a short
timeout and reopened after an error; nothing here runs on the receiver's thread.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from config import mask_sensitive_url
from metrics import queue_metrics
from services import queue_health
from services.broker_queues import BrokerReading, QueueProbe, probe_for
from services.queue_registry import (
    SOURCE_TASK_SENT,
    QueueRegistry,
    history_change,
)
from services.worker_activity import WorkerActivity
from services.worker_inspector import WorkerInspector, build_control_app

logger = logging.getLogger(__name__)

CHANGE_WINDOW_SECONDS = 300.0
# A worker that did not answer an inspect is asked again after this long.
INSPECT_RETRY_SECONDS = 15.0
# A worker sends worker-online before its remote control consumer is up (Celery starts the
# event dispatcher, then mingle, then the control step), so it is asked this long after.
ONLINE_ASK_DELAY_SECONDS = 3.0


def _split(raw: str | None) -> list[str]:
    return [part.strip() for part in (raw or "").split(",") if part.strip()]


def _env_number(name: str, default: float, minimum: float = 0.0) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return max(minimum, float(raw))
    except ValueError:
        logger.warning("%s=%r is not a number; using %s", name, raw, default)
        return default


@dataclass(frozen=True)
class QueueSettings:
    queues: tuple[str, ...] = ()
    poll_seconds: float = 10.0
    inspect_seconds: float = 300.0
    inspect_timeout_seconds: float = 2.0
    max_queues: int = 200
    metrics_max_series: int = 100
    history_minutes: float = 30.0

    @classmethod
    def from_env(cls) -> QueueSettings:
        return cls(
            queues=tuple(_split(os.getenv("KANCHI_QUEUES"))),
            poll_seconds=_env_number("KANCHI_QUEUE_POLL_SECONDS", cls.poll_seconds),
            inspect_seconds=_env_number(
                "KANCHI_QUEUE_INSPECT_SECONDS", cls.inspect_seconds, minimum=10.0
            ),
            inspect_timeout_seconds=_env_number(
                "KANCHI_QUEUE_INSPECT_TIMEOUT_SECONDS", cls.inspect_timeout_seconds, minimum=0.1
            ),
            max_queues=int(_env_number("KANCHI_QUEUE_MAX", cls.max_queues, minimum=1)),
            metrics_max_series=int(
                _env_number("KANCHI_QUEUE_METRICS_MAX_SERIES", cls.metrics_max_series)
            ),
            history_minutes=_env_number(
                "KANCHI_QUEUE_HISTORY_MINUTES", cls.history_minutes, minimum=1.0
            ),
        )

    @property
    def enabled(self) -> bool:
        return self.poll_seconds > 0


@dataclass
class BrokerStatus:
    role: str = "stopped"
    transport: str | None = None
    available: bool = False
    reason: str | None = "Kanchi has not polled the broker yet."
    polled_at: float | None = None
    unacked_total: int | None = None
    workers_answered_at: float | None = None
    error_since: float | None = None


class QueueMetricsExporter:
    """Prometheus series per queue, at most ``max_series`` queues.

    Queue names are a bounded set in practice, but a producer can send to any name. The
    first ``max_series`` queues (in the order they were first exported) get series; the rest
    are counted in ``kanchi_queue_series_dropped`` and get none, until an exported queue is
    forgotten. A queue whose depth is unknown has no series rather than a zero.
    """

    def __init__(self, max_series: int):
        self.max_series = max_series
        self.exported: list[str] = []

    def publish(self, values: dict[str, tuple[int | None, int | None, int | None, float | None]]):
        for name in [n for n in self.exported if n not in values]:
            self._remove(name)
        dropped = 0
        for name in sorted(values):
            if name not in self.exported:
                if len(self.exported) >= self.max_series:
                    dropped += 1
                    continue
                self.exported.append(name)
            ready, unacked, consumers, oldest_age = values[name]
            self._set(queue_metrics.queue_messages, name, ready)
            self._set(queue_metrics.queue_unacked_messages, name, unacked)
            self._set(queue_metrics.queue_consumers, name, consumers)
            self._set(queue_metrics.queue_oldest_message_age_seconds, name, oldest_age)
        queue_metrics.queue_series_dropped.set(dropped)

    def clear(self) -> None:
        for name in list(self.exported):
            self._remove(name)
        queue_metrics.queue_series_dropped.set(0)
        queue_metrics.queues_needing_attention.set(0)

    @staticmethod
    def _set(gauge, name: str, value) -> None:
        if value is None:
            try:
                gauge.remove(name)
            except KeyError:
                pass
        else:
            gauge.labels(queue=name).set(value)

    def _remove(self, name: str) -> None:
        for gauge in (
            queue_metrics.queue_messages,
            queue_metrics.queue_unacked_messages,
            queue_metrics.queue_consumers,
            queue_metrics.queue_oldest_message_age_seconds,
        ):
            try:
                gauge.remove(name)
            except KeyError:
                pass
        if name in self.exported:
            self.exported.remove(name)


class QueueMonitor:
    def __init__(
        self,
        settings: QueueSettings,
        *,
        broker_url: str,
        monitor: Any = None,
        is_leader: Callable[[], bool] = lambda: True,
        db_manager: Any = None,
        activity: WorkerActivity | None = None,
        inspector: WorkerInspector | None = None,
        connection_factory: Callable[[], Any] | None = None,
        probe_factory: Callable[[Any], QueueProbe] = probe_for,
        clock: Callable[[], float] = time.time,
    ):
        self.settings = settings
        self.broker_url = broker_url
        self.monitor = monitor
        self.is_leader = is_leader
        self.db_manager = db_manager
        self.clock = clock
        self.registry = QueueRegistry(
            settings.queues,
            max_queues=settings.max_queues,
            history_seconds=settings.history_minutes * 60,
            poll_seconds=settings.poll_seconds or 10.0,
        )
        self.activity = activity
        self._control_app = None
        self.inspector = inspector or WorkerInspector(
            app_factory=self._app, timeout=settings.inspect_timeout_seconds
        )
        self._connection_factory = connection_factory or self._open_connection
        self._probe_factory = probe_factory
        self._connection: Any = None
        self._probe: QueueProbe | None = None
        self.status = BrokerStatus()
        self.exporter = QueueMetricsExporter(settings.metrics_max_series)
        # Workers that came online, and when to ask them for their queues.
        self._pending_workers: dict[str, float] = {}
        self._asked_at: dict[str, float] = {}
        self._discovered_at = 0.0
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------------ lifecycle

    def start(self) -> None:
        if not self.settings.enabled:
            logger.info("Queue depth polling is off (KANCHI_QUEUE_POLL_SECONDS=0)")
            self.status.reason = "Queue depth polling is turned off (KANCHI_QUEUE_POLL_SECONDS=0)."
            return
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="kanchi-queue-monitor", daemon=True)
        self._thread.start()
        logger.info(
            "Queue monitor started (poll every %.0fs, workers asked every %.0fs)",
            self.settings.poll_seconds,
            self.settings.inspect_seconds,
        )

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout)
            self._thread = None
        self._close()
        self.exporter.clear()
        queue_metrics.queue_depth_available.set(0)
        self.status.role = "stopped"

    def worker_online(self, hostname: str, event_type: str | None = None) -> None:
        """A worker came online (receiver thread): ask it for its queues once its remote
        control can answer."""
        if event_type not in (None, "worker-online"):
            return
        with self._lock:
            self._pending_workers[hostname] = self.clock() + ONLINE_ASK_DELAY_SECONDS
        self._wake.set()

    def queue_seen(self, name: str, at: float) -> None:
        """A task-sent event named a queue (receiver thread)."""
        self.registry.add(name, SOURCE_TASK_SENT, at)

    def queue_of_worker(self, hostname: str) -> str | None:
        """The worker's queue when it consumes exactly one, else None."""
        queues = self.registry.worker_queues(hostname)
        return queues[0] if queues and len(queues) == 1 else None

    def _run(self) -> None:
        while not self._stop.is_set():
            started = self.clock()
            try:
                self.poll_once()
            except Exception as exc:  # pylint: disable=broad-except
                logger.error("Queue monitor round failed: %s", exc, exc_info=True)
            elapsed = self.clock() - started
            wait = self.settings.poll_seconds - elapsed
            with self._lock:
                if self._pending_workers:
                    wait = min(wait, min(self._pending_workers.values()) - self.clock())
            self._wake.wait(max(0.5, wait))
            self._wake.clear()

    # ------------------------------------------------------------------ one round

    def poll_once(self) -> None:
        now = self.clock()
        if not self.is_leader():
            if self.status.role != "standby":
                self._close()
                self.exporter.clear()
                queue_metrics.queue_depth_available.set(0)
            self.status = BrokerStatus(
                role="standby",
                reason="This process does not ingest events (another Kanchi process holds the "
                "ingest lock), so it does not poll the broker.",
            )
            return
        self.status.role = "leader"
        try:
            self._ensure_probe()
            assert self._probe is not None
            self._refresh_workers(now)
            self._discover(now)
            names = self.registry.names()
            reading = (
                self._probe.read(names)
                if names
                else BrokerReading(
                    transport=self._probe.transport,
                    available=self._probe.available,
                    reason=self._probe.reason,
                )
            )
        except Exception as exc:  # pylint: disable=broad-except
            self._failed(exc, now)
            return
        self._apply(reading, now)

    def _app(self) -> Any:
        if self._control_app is None:
            self._control_app = build_control_app(self.broker_url)
        return self._control_app

    def _open_connection(self) -> Any:
        connection = self._app().connection_for_write()
        connection.ensure_connection(max_retries=1, timeout=5)
        return connection

    def _ensure_probe(self) -> None:
        if self._connection is None:
            self._connection = self._connection_factory()
            self._probe = self._probe_factory(self._connection)
            self.status.transport = self._probe.transport

    def _close(self) -> None:
        connection, self._connection, self._probe = self._connection, None, None
        if connection is not None:
            try:
                connection.release()
            except Exception:  # pylint: disable=broad-except
                pass

    def _failed(self, exc: Exception, now: float) -> None:
        if self.status.error_since is None:
            logger.warning(
                "Cannot read queue depth from %s: %s", mask_sensitive_url(self.broker_url), exc
            )
            self.status.error_since = now
        self._close()
        self.status.available = False
        self.status.reason = f"The broker could not be read: {exc}"
        self.exporter.clear()
        queue_metrics.queue_depth_available.set(0)

    def _online_workers(self) -> set[str]:
        if self.monitor is None:
            return set()
        workers = self.monitor.get_workers_info()
        return {host for host, info in workers.items() if info.get("status") == "online"}

    def _refresh_workers(self, now: float) -> None:
        if self.monitor is None:
            return
        known = set(self.monitor.get_workers_info())
        for hostname in list(self.registry.workers()):
            if hostname not in known:
                self.registry.forget_worker(hostname)
                self._asked_at.pop(hostname, None)
                if self.activity is not None:
                    self.activity.forget_worker(hostname)
        online = self._online_workers()
        with self._lock:
            pending = {host for host, at in self._pending_workers.items() if at <= now}
            self._pending_workers = {
                host: at
                for host, at in self._pending_workers.items()
                if host not in pending and host in online
            }
            waiting = set(self._pending_workers)
        due = pending & online
        for hostname in online - waiting:
            fetched = self.registry.worker_fetched_at(hostname)
            asked = self._asked_at.get(hostname, 0.0)
            if fetched is None and now - asked >= INSPECT_RETRY_SECONDS:
                due.add(hostname)
            elif fetched is not None and now - fetched >= self.settings.inspect_seconds:
                due.add(hostname)
        if not due:
            return
        for hostname in due:
            self._asked_at[hostname] = now
        try:
            replies = self.inspector.active_queues(sorted(due), connection=self._connection)
        except Exception as exc:  # pylint: disable=broad-except
            logger.info("Could not ask workers for their queues: %s", exc)
            return
        for hostname, queues in (replies or {}).items():
            self.registry.set_worker_queues(hostname, queues, now)
        if replies:
            self.status.workers_answered_at = now

    def _discover(self, now: float) -> None:
        assert self._probe is not None
        if now - self._discovered_at < self.settings.inspect_seconds:
            return
        self._discovered_at = now
        try:
            names = self._probe.discover()
        except Exception as exc:  # pylint: disable=broad-except
            logger.info("Could not list queues on the broker: %s", exc)
            return
        if names or self._probe.transport == "redis":
            self.registry.set_broker_queues(names)

    def _apply(self, reading: BrokerReading, now: float) -> None:
        self.status.transport = reading.transport
        self.status.available = reading.available
        self.status.reason = reading.reason
        self.status.polled_at = now
        self.status.unacked_total = reading.unacked_total
        if self.status.error_since is not None:
            logger.info("Reading queue depth again")
            self.status.error_since = None
        queue_metrics.queue_depth_available.set(1 if reading.available else 0)
        if not reading.available:
            self.exporter.clear()
            return

        online = self._online_workers()
        any_worker_known = bool(self.registry.workers())
        # "No consumer" is said only once every online worker has said which queues it
        # takes from: a pod that just replaced another has not answered yet.
        all_answered = all(self.registry.worker_fetched_at(host) is not None for host in online)
        exported: dict[str, tuple[int | None, int | None, int | None, float | None]] = {}
        oldest_ids: dict[str, tuple[str, ...]] = {}
        for name, queue_reading in reading.queues.items():
            consumers = queue_reading.consumers
            if consumers is None and any_worker_known:
                counted = len(self.registry.consumers_of(name, online))
                consumers = counted if counted or all_answered else None
            self.registry.record(queue_reading, now, consumers)
            if queue_reading.oldest_task_ids:
                oldest_ids[name] = queue_reading.oldest_task_ids
        self._resolve_oldest(oldest_ids)
        for queue in self.registry.queues():
            if queue.reading is None or queue.measured_at != now:
                continue
            age = now - queue.oldest_sent_at if queue.oldest_sent_at else None
            consumers = queue.history[-1].consumers if queue.history else None
            exported[queue.name] = (queue.reading.ready, queue.reading.unacked, consumers, age)
        self.exporter.publish(exported)
        queue_metrics.queues_needing_attention.set(
            sum(1 for summary in self.summaries(now) if summary["attention"]["needs_attention"])
        )
        self.registry.expire(now)

    def _resolve_oldest(self, oldest_ids: dict[str, tuple[str, ...]]) -> None:
        """Find when the oldest waiting message of each queue was sent (task-sent events)."""
        for name in self.registry.names():
            if name not in oldest_ids:
                self.registry.set_oldest(name, None, None)
        if not oldest_ids or self.db_manager is None:
            for name, ids in oldest_ids.items():
                self.registry.set_oldest(name, ids[0], None)
            return
        all_ids = sorted({task_id for ids in oldest_ids.values() for task_id in ids})
        sent_at: dict[str, float] = {}
        try:
            from database import TaskEventDB, as_utc

            with self.db_manager.get_session() as session:
                rows = (
                    session.query(TaskEventDB.task_id, TaskEventDB.timestamp)
                    .filter(
                        TaskEventDB.task_id.in_(all_ids),
                        TaskEventDB.event_type == "task-sent",
                    )
                    .all()
                )
            for task_id, timestamp in rows:
                stamp = as_utc(timestamp)
                if stamp is not None:
                    sent_at[task_id] = stamp.timestamp()
        except Exception as exc:  # pylint: disable=broad-except
            logger.debug("Could not look up when waiting tasks were sent: %s", exc)
        for name, ids in oldest_ids.items():
            known = [(sent_at[task_id], task_id) for task_id in ids if task_id in sent_at]
            if known:
                when, task_id = min(known)
                self.registry.set_oldest(name, task_id, when)
            else:
                self.registry.set_oldest(name, ids[0], None)

    # ------------------------------------------------------------------ reading

    def summaries(self, now: float | None = None) -> list[dict[str, Any]]:
        now = self.clock() if now is None else now
        online = self._online_workers()
        return [self._summary(queue, now, online) for queue in self.registry.queues()]

    def _summary(self, queue, now: float, online: set[str]) -> dict[str, Any]:
        reading = queue.reading
        last = queue.history[-1] if queue.history else None
        change, covered = history_change(queue.history, CHANGE_WINDOW_SECONDS, now)
        sent_rate, finished_rate = (
            self.activity.queue_rates(queue.name) if self.activity else (None, None)
        )
        fresh = (
            queue.measured_at is not None
            and self.status.available
            and now - queue.measured_at <= max(3 * self.settings.poll_seconds, 30.0)
        )
        summary = {
            "name": queue.name,
            "sources": sorted(queue.sources),
            "exists": reading.exists if reading else None,
            "depth": reading.ready if reading and fresh else None,
            "unacked": reading.unacked if reading and fresh else None,
            "consumers": last.consumers if last and fresh else None,
            "consumers_from": (
                None
                if not reading or not fresh
                else "broker"
                if reading.consumers is not None
                else "workers"
                if last and last.consumers is not None
                else None
            ),
            "workers": self.registry.consumers_of(queue.name, online),
            "depth_change": change if fresh else None,
            "change_window_seconds": round(covered, 1) if covered and fresh else None,
            "oldest_task_id": queue.oldest_task_id if fresh else None,
            "oldest_age_seconds": (
                round(now - queue.oldest_sent_at, 1) if queue.oldest_sent_at and fresh else None
            ),
            "by_priority": dict(reading.by_priority) if reading and fresh else {},
            "sent_per_minute": sent_rate,
            "finished_per_minute": finished_rate,
            "measured_at": _iso(queue.measured_at),
            "error": reading.error if reading else None,
        }
        summary["attention"] = queue_health.assess(summary, self.status)
        return summary

    def summary(self, name: str) -> dict[str, Any] | None:
        queue = self.registry.get(name)
        if queue is None:
            return None
        now = self.clock()
        return self._summary(queue, now, self._online_workers())

    def history(self, name: str) -> list[dict[str, Any]]:
        queue = self.registry.get(name)
        if queue is None:
            return []
        return [
            {
                "at": _iso(sample.at),
                "depth": sample.ready,
                "unacked": sample.unacked,
                "consumers": sample.consumers,
            }
            for sample in list(queue.history)
        ]

    def depth_of(self, name: str) -> tuple[int | None, int | None]:
        """(ready, consumers) from the latest fresh reading, for the stuck-task hints."""
        summary = self.summary(name)
        if summary is None:
            return None, None
        return summary["depth"], summary["consumers"]


def _iso(value: float | None) -> str | None:
    if value is None:
        return None
    return datetime.fromtimestamp(value, tz=UTC).isoformat()
