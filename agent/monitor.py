"""Simplified Celery event monitor."""

import functools
import hashlib
import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from celery import Celery

from config import mask_sensitive_url
from constants import EventType
from ingest_pipeline import IngestSettings
from ingest_rules import dedupe_key, event_time
from metrics import ingest_metrics
from models import TaskEvent, TaskProgressEvent, TaskStepsEvent, WorkerEvent
from services.ingest_service import Envelope

logger = logging.getLogger(__name__)

_RECONNECT_BASE_DELAY = 1  # seconds
_RECONNECT_MAX_DELAY = 60  # seconds
_RECONNECT_MULTIPLIER = 2
# AMQP heartbeat for the event connection. Without one a half-open TCP connection (a
# broker that vanished without a FIN) is never noticed and the monitor waits forever.
# Detection takes about two intervals. Transports without heartbeats ignore it.
_BROKER_HEARTBEAT_SECONDS = 60
_HEARTBEAT_CHECK_INTERVAL = 1.0  # seconds


def _check_heartbeats_while_consuming(receiver, on_ready: Callable[[], None] | None = None) -> None:
    """Call ``heartbeat_check`` about once a second for as long as ``receiver`` consumes.

    kombu's consume loop only checks heartbeats when no message arrived for a second.
    Under a steady event stream that never happens, so no heartbeat would be sent and
    the broker would drop the connection after two intervals.
    """
    state: dict[str, Any] = {"connection": None, "checked_at": 0.0}
    on_consume_ready = receiver.on_consume_ready

    def remember_connection(connection, channel, consumers, **kwargs):
        state["connection"] = connection
        result = on_consume_ready(connection, channel, consumers, **kwargs)
        if on_ready is not None:
            on_ready()
        return result

    def check(*_args, **_kwargs):
        now = time.monotonic()
        if state["connection"] is not None and now - state["checked_at"] >= (
            _HEARTBEAT_CHECK_INTERVAL
        ):
            state["checked_at"] = now
            state["connection"].heartbeat_check()

    receiver.on_consume_ready = remember_connection
    receiver.on_iteration = check


class CeleryEventMonitor:
    """Monitor Celery events and handle them simply."""

    def __init__(
        self,
        broker_url: str = "amqp://guest@localhost//",
        allow_pickle_serialization: bool = False,
        settings: IngestSettings | None = None,
        queue_identity: str | None = None,
    ):
        self.broker_url = broker_url
        self.settings = settings or IngestSettings()
        # Names Kanchi's event queue on RabbitMQ so it survives a reconnect (see
        # _queue_options); None keeps Celery's random, auto-delete queue.
        self.queue_identity = queue_identity
        # When set, events go to the ingest pipeline instead of the callbacks.
        self.pipeline = None
        self.app = Celery(broker=broker_url, task_send_sent_event=True)
        self.app.conf.update(
            accept_content=["json"],
            task_serializer="json",
            result_serializer="json",
            event_serializer="json",
        )

        if allow_pickle_serialization:
            self.app.conf.accept_content.append("application/x-python-serialize")
            logger.warning(
                "Pickle deserialization ENABLED for Celery monitor; "
                "only use when all message producers are trusted."
            )

        self.state = None
        self.task_callback: Callable | None = None
        self.worker_callback: Callable | None = None
        self.progress_callback: Callable | None = None
        self.steps_callback: Callable | None = None
        self.workers: dict[str, dict[str, Any]] = {}
        # Fed on this thread with every task event (services/worker_activity.py), and
        # told when a worker comes online (queue_monitor.py asks it for its queues).
        self.activity: Any = None
        self.worker_listeners: list[Callable[[str, str], None]] = []
        self._stop = False
        # Read by /api/health. connected: the event consumer is attached to the broker
        # and consuming. last_event_at: time.time() of the last event received.
        self.connected = False
        self.last_event_at: float | None = None
        self.reconnects = 0
        self._receiver = None
        self._connection = None

    def set_task_callback(self, callback: Callable[[TaskEvent], None]):
        """Set callback for task events."""
        self.task_callback = callback

    def set_worker_callback(self, callback: Callable[[WorkerEvent], None]):
        """Set callback for worker events."""
        self.worker_callback = callback

    def set_progress_callback(self, callback: Callable[[TaskProgressEvent], None]):
        """Set callback for task progress events."""
        self.progress_callback = callback

    def set_steps_callback(self, callback: Callable[[TaskStepsEvent], None]):
        """Set callback for task steps events."""
        self.steps_callback = callback

    def set_pipeline(self, pipeline) -> None:
        """Send every event to ``pipeline`` (an IngestPipeline) instead of the callbacks."""
        self.pipeline = pipeline
        pipeline.on_wait = self._keep_connection_alive

    def _deliver(self, item, callback: Callable | None, received_at: float, key=None) -> None:
        if self.pipeline is not None:
            self.pipeline.submit(Envelope(item, received_at, key))
        elif callback is not None:
            callback(item)

    def clock(self) -> float:
        """When an event reached Kanchi, in seconds since the epoch.

        A test that replays a recorded stream replaces this on its monitor, so the stream's
        own times stay believable however old the recording is (see ingest_rules.event_time).
        """
        return time.time()

    def _event_time(self, event: dict[str, Any], received_at: float) -> datetime:
        when, fallback = event_time(
            event,
            received_at,
            self.settings.clock_skew_seconds,
            self.settings.max_event_age_seconds,
        )
        if fallback is not None:
            ingest_metrics.clock_fallback_total.labels(reason=fallback).inc()
            if fallback != "missing":
                logger.debug(
                    "Clock of %s is %s of Kanchi's; using the receive time",
                    event.get("hostname"),
                    fallback,
                )
        return when

    def _invalid(self) -> None:
        if self.pipeline is not None:
            self.pipeline.count_dropped("invalid")
        else:
            ingest_metrics.events_dropped_total.labels(reason="invalid").inc()

    def _handle_task_event(self, event: dict[str, Any]):
        """Handle task events."""
        received_at = self.clock()
        self.last_event_at = received_at
        try:
            if self.state:
                self.state.event(event)

            task_name = event.get("name")
            task_id = event.get("uuid", "")
            event_type = event.get("type", "")

            # Only task-sent and task-received carry the name; Celery's State remembers
            # it for recent tasks. When neither knows it, the event handler recovers the
            # name stored for the task instead of renaming it "unknown".
            if not task_name and self.state and task_id:
                task = self.state.tasks.get(task_id)
                task_name = getattr(task, "name", None) if task else None

            task_event = TaskEvent.from_celery_event(event, task_name)
            task_event.timestamp = self._event_time(event, received_at)
            if self.activity is not None:
                self.activity.observe_task(task_event)

            logger.debug(f"Task {event_type}: {task_name}[{task_id}]")

            self._deliver(task_event, self.task_callback, received_at, dedupe_key(event))

        except Exception as e:
            self._invalid()
            logger.error(f"Error handling task event: {e}", exc_info=True)

    def _handle_progress_event(self, event: dict[str, Any]):
        """Handle custom task progress events."""
        received_at = self.clock()
        self.last_event_at = received_at
        try:
            progress_event = TaskProgressEvent.from_celery_event(event)
            progress_event.timestamp = self._event_time(event, received_at)
            self._deliver(progress_event, self.progress_callback, received_at)
        except Exception as exc:
            self._invalid()
            logger.error(f"Error handling progress event: {exc}", exc_info=True)

    def _handle_steps_event(self, event: dict[str, Any]):
        """Handle custom task steps events."""
        received_at = self.clock()
        self.last_event_at = received_at
        try:
            steps = event.get("steps") or []
            steps_event = TaskStepsEvent(
                task_id=event.get("task_id", ""),
                task_name=event.get("task_name", ""),
                steps=steps,
                timestamp=self._event_time(event, received_at),
            )
            self._deliver(steps_event, self.steps_callback, received_at)
        except Exception as exc:
            self._invalid()
            logger.error(f"Error handling steps event: {exc}", exc_info=True)

    def _handle_worker_event(self, event: dict[str, Any], event_type: str):
        """Handle worker events.

        ``self.workers`` is updated here, on the receiver thread, with the time Kanchi
        received the event: the health monitor judges workers by when their heartbeats
        arrived, not by when they are written.
        """
        received_at = self.clock()
        self.last_event_at = received_at
        try:
            hostname = event.get("hostname", "unknown")
            timestamp = datetime.fromtimestamp(received_at, tz=UTC)

            if hostname not in self.workers:
                self.workers[hostname] = {}

            if event_type == EventType.WORKER_ONLINE.value:
                self.workers[hostname].update(
                    {
                        "status": "online",
                        "timestamp": timestamp,
                        "sw_ident": event.get("sw_ident"),
                        "sw_ver": event.get("sw_ver"),
                        "sw_sys": event.get("sw_sys"),
                        "online_since": timestamp,
                        "offline_since": None,
                        "offline_reason": None,
                    }
                )
                logger.info(f"Worker online: {hostname}")

            elif event_type == EventType.WORKER_OFFLINE.value:
                self.workers[hostname].update(
                    {
                        "status": "offline",
                        "timestamp": timestamp,
                        "online_since": None,
                        "offline_since": timestamp,
                        "offline_reason": "shut_down",
                    }
                )
                logger.warning(f"Worker offline: {hostname}")

            elif event_type == EventType.WORKER_HEARTBEAT.value:
                if self.workers[hostname].get("status") == "offline":
                    # Heard again after Kanchi marked it offline: it is back from now on.
                    self.workers[hostname]["online_since"] = timestamp
                self.workers[hostname].update(
                    {
                        "status": "online",
                        "timestamp": timestamp,
                        "active": event.get("active", 0),
                        "processed": event.get("processed", 0),
                        "pool": event.get("pool"),
                        "loadavg": event.get("loadavg"),
                        "freq": event.get("freq"),
                        "offline_since": None,
                        "offline_reason": None,
                    }
                )
                logger.debug(f"Worker heartbeat: {hostname} - Active: {event.get('active', 0)}")

            if event_type == EventType.WORKER_ONLINE.value:
                for listener in self.worker_listeners:
                    try:
                        listener(hostname, event_type)
                    except Exception as exc:  # pylint: disable=broad-except
                        logger.debug("Worker listener failed: %s", exc)

            if self.worker_callback or self.pipeline is not None:
                worker_event = WorkerEvent.from_celery_event(event)
                worker_event.timestamp = self._event_time(event, received_at)
                self._deliver(worker_event, self.worker_callback, received_at)

        except Exception as e:
            self._invalid()
            logger.error(f"Error handling worker event: {e}", exc_info=True)

    def mark_worker_offline(self, hostname: str, at: datetime | None = None) -> None:
        """Record that a worker stopped sending heartbeats (called by the health monitor)
        at ``at`` (now by default): ``offline_since``. Its ``timestamp`` stays the time it
        was last heard from."""
        worker = self.workers.get(hostname)
        if worker is not None:
            worker["status"] = "offline"
            worker["offline_since"] = at or datetime.now(UTC)
            worker["offline_reason"] = "silent"
            worker["online_since"] = None

    def prune_offline_workers(self, offline_since: datetime) -> list[str]:
        """Forget workers that are offline and were last seen before ``offline_since``.

        Without this the list (and every per-worker metric series) grows with every pod
        name a cluster ever had. Returns the hostnames removed.
        """
        removed = [
            hostname
            for hostname, worker in list(self.workers.items())
            if worker.get("status") == "offline"
            and isinstance(worker.get("timestamp"), datetime)
            and worker["timestamp"] < offline_since
        ]
        for hostname in removed:
            self.workers.pop(hostname, None)
        return removed

    def get_workers_info(self) -> dict[str, dict[str, Any]]:
        """Get current worker states."""
        return self.workers.copy()

    def stop(self):
        """Stop consuming: the capture loop returns within about a second."""
        self._stop = True
        receiver = self._receiver
        if receiver is not None:
            receiver.should_stop = True

    def rearm(self) -> None:
        """Allow start_monitoring to run again after stop()."""
        self._stop = False

    def stable_queue_name(self) -> str | None:
        """The event queue's stable name when the broker is RabbitMQ, else None."""
        scheme = (self.broker_url or "").split("://", 1)[0].split("+", 1)[0].lower()
        if scheme in ("amqp", "amqps", "pyamqp") and self.settings.event_queue_expires_seconds > 0:
            name = self.queue_name()
            return f"celeryev.{name}" if name else None
        return None

    def is_receiving(self) -> bool:
        """True while events are read from the broker as they arrive.

        False while not consuming, and while the receiver waits for room in a full
        ingest queue: heartbeats then stay on the broker, so silence proves nothing.
        """
        if not self.is_consuming():
            return False
        return self.pipeline is None or not self.pipeline.receiver_blocked()

    def queue_name(self) -> str | None:
        """Stable node id of Kanchi's event queue, or None for a random one."""
        if self.settings.event_queue_name:
            return self.settings.event_queue_name
        if not self.queue_identity:
            return None
        seed = "|".join(
            [
                self.queue_identity,
                str(self.settings.event_queue_ttl_seconds),
                str(self.settings.event_queue_expires_seconds),
            ]
        )
        return "kanchi-" + hashlib.sha256(seed.encode()).hexdigest()[:16]

    def _queue_options(self, connection) -> dict[str, Any]:
        """Arguments for Kanchi's event queue on the broker.

        The message TTL (Celery's default is 5 s) is how long events wait while Kanchi
        is not reading, e.g. while the receiver waits for a full ingest queue.

        On RabbitMQ the queue also gets a stable name, is not deleted when Kanchi
        disconnects and expires after ``event_queue_expires_seconds`` without a
        consumer: a reconnect or a restart resumes the same queue, so events from the
        gap are delivered instead of lost. The name derives from the installation ID
        stored in the database (install_identity.py), the database URL and the queue
        arguments, so separate Kanchi installations never share a queue (two consumers
        of one queue would each get half the events) and changed arguments never meet
        an existing queue declared with others. Other transports keep a new
        auto-delete queue per connection: Redis delivers Celery events by pub/sub,
        which keeps nothing for a subscriber that is not connected, so a stable name
        would gain nothing there.
        """
        options: dict[str, Any] = {"queue_ttl": self.settings.event_queue_ttl_seconds}
        name = self.queue_name()
        driver = getattr(getattr(connection, "transport", None), "driver_type", None)
        if name and driver == "amqp" and self.settings.event_queue_expires_seconds > 0:
            options.update(
                node_id=name,
                queue_durable=True,
                queue_exclusive=False,
                queue_expires=self.settings.event_queue_expires_seconds,
            )
        return options

    def _keep_connection_alive(self) -> None:
        """Send an AMQP heartbeat while the receiver waits for a full ingest queue.

        Waiting happens inside an event callback, so kombu's own heartbeat check does
        not run; without this the broker would close the connection (and delete an
        auto-delete queue) after two heartbeat intervals.
        """
        connection = self._connection
        transport_connection = getattr(connection, "connection", None)
        send = getattr(transport_connection, "send_heartbeat", None)
        if callable(send):
            send()

    def _run_once(self):
        """Open one broker connection and capture events until it closes."""
        with self.app.connection(heartbeat=_BROKER_HEARTBEAT_SECONDS) as connection:
            handlers = {
                EventType.TASK_SENT.value: self._handle_task_event,
                EventType.TASK_RECEIVED.value: self._handle_task_event,
                EventType.TASK_STARTED.value: self._handle_task_event,
                EventType.TASK_SUCCEEDED.value: self._handle_task_event,
                EventType.TASK_FAILED.value: self._handle_task_event,
                EventType.TASK_RETRIED.value: self._handle_task_event,
                EventType.TASK_REVOKED.value: self._handle_task_event,
                EventType.WORKER_ONLINE.value: lambda event: self._handle_worker_event(
                    event, EventType.WORKER_ONLINE.value
                ),
                EventType.WORKER_OFFLINE.value: lambda event: self._handle_worker_event(
                    event, EventType.WORKER_OFFLINE.value
                ),
                EventType.WORKER_HEARTBEAT.value: lambda event: self._handle_worker_event(
                    event, EventType.WORKER_HEARTBEAT.value
                ),
                EventType.TASK_PROGRESS.value: self._handle_progress_event,
                EventType.TASK_STEPS.value: self._handle_steps_event,
            }
            recv = self.app.events.Receiver(
                connection, handlers=handlers, **self._queue_options(connection)
            )
            # Keep the sender's epoch as sent: "localizing" shifts it by the difference
            # between the sender's and Kanchi's time zones (see ingest_rules.event_time).
            recv.event_from_message = functools.partial(recv.event_from_message, localize=False)
            _check_heartbeats_while_consuming(recv, on_ready=self._on_consuming)
            self._receiver = recv
            self._connection = connection
            if self._stop:
                recv.should_stop = True
            try:
                recv.capture(limit=None, timeout=None, wakeup=True)
            finally:
                self.connected = False
                self._receiver = None
                self._connection = None

    def _on_consuming(self):
        self.connected = True
        logger.info("Monitoring Celery events...")

    def is_consuming(self) -> bool:
        """True while the event consumer is attached to the broker."""
        return self.connected

    def start_monitoring(self):
        """Start monitoring Celery events, reconnecting automatically on broker disconnects.

        Uses exponential backoff (1s → 60s) between reconnect attempts so that
        a flapping broker does not spin the thread at full speed.  The loop only
        exits when ``stop()`` is called or a ``KeyboardInterrupt`` is received.
        """
        logger.info(
            "Starting Celery event monitor - Broker: %s",
            mask_sensitive_url(self.broker_url),
        )
        delay = _RECONNECT_BASE_DELAY
        first = True

        while not self._stop:
            if not first:
                self.reconnects += 1
                ingest_metrics.receiver_reconnects_total.inc()
            first = False
            # Fresh State on every (re)connect: stale in-memory worker data is
            # discarded and rebuilt from the first heartbeats after reconnection.
            self.state = self.app.events.State()
            try:
                self._run_once()
                # recv.capture() returns without raising only when the broker
                # closed the connection cleanly (e.g. graceful broker restart).
                # Reconnect just as we would for an error.
                if not self._stop:
                    logger.warning(
                        "Event stream closed by broker; reconnecting in %ds...",
                        _RECONNECT_BASE_DELAY,
                    )
            except KeyboardInterrupt:
                logger.info("Monitoring stopped by user")
                break
            except Exception as exc:
                if self._stop:
                    break
                logger.error(
                    "Error in event monitoring, reconnecting in %ds: %s",
                    delay,
                    exc,
                )
            else:
                # Clean close: reset backoff so the next reconnect is fast.
                delay = _RECONNECT_BASE_DELAY
                if not self._stop:
                    time.sleep(delay)
                continue

            if not self._stop:
                time.sleep(delay)
                delay = min(delay * _RECONNECT_MULTIPLIER, _RECONNECT_MAX_DELAY)
