"""The bounded queue between the broker's event receiver and the database writer.

The receiver thread only builds each event and hands it to ``IngestPipeline.submit``.
One writer thread takes batches off the queue (up to ``batch_size`` events, or whatever
arrived within ``batch_wait`` of the first) and passes each batch to
``EventHandler.process_batch``, which writes it in one transaction and, after the commit,
broadcasts it and hands it to the workflow engine.

When the queue is full the receiver waits (``block``, the default): Kanchi stops reading
from the broker, so events wait there instead. RabbitMQ keeps them in Kanchi's queue for
the queue's message TTL. Redis delivers events by pub/sub and keeps only what fits in
the subscriber's output buffer (``client-output-buffer-limit pubsub``, by default 32 MB,
or 8 MB for 60 s); past that it closes the connection, the buffered events are lost and
Kanchi reconnects (counted as a receiver reconnect, not as dropped events). If the
receiver has waited ``max_block`` seconds, or the policy is ``drop``, it drops events
until there is room. Every event lost on Kanchi's side is counted, by reason.

A batch that fails with a database outage (connection lost, database locked) is retried
until it is written or Kanchi shuts down. A batch that fails for any other reason is
written one event at a time, so one bad event is dropped (and counted) instead of
the batch.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from collections import Counter, deque
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import exc as sa_exc

from metrics import ingest_metrics
from services.ingest_service import Envelope

logger = logging.getLogger(__name__)

WHEN_FULL_BLOCK = "block"
WHEN_FULL_DROP = "drop"

# How long the writer keeps flushing on shutdown before it gives up on what is left.
SHUTDOWN_FLUSH_SECONDS = 10.0
# Retry delays for a batch that failed with a database outage.
_RETRY_BASE_SECONDS = 0.5
_RETRY_MAX_SECONDS = 30.0
# While the receiver waits for room it calls on_wait this often (broker heartbeats).
_WAIT_TICK_SECONDS = 5.0


def _env_int(name: str, default: int, minimum: int = 0) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return max(minimum, int(raw))
    except ValueError:
        logger.warning("%s=%r is not a whole number; using %s", name, raw, default)
        return default


def _env_float(name: str, default: float, minimum: float = 0.0) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return max(minimum, float(raw))
    except ValueError:
        logger.warning("%s=%r is not a number; using %s", name, raw, default)
        return default


@dataclass(frozen=True)
class IngestSettings:
    """Ingest settings, read from the environment when ``from_env`` is called."""

    queue_size: int = 10_000
    batch_size: int = 500
    batch_wait_seconds: float = 0.2
    when_full: str = WHEN_FULL_BLOCK
    # How long a receiver waits for room before dropping; None: by broker, see
    # for_broker().
    max_block_seconds: float | None = None
    # Message TTL of Kanchi's event queue on the broker (Celery's default is 5 s).
    event_queue_ttl_seconds: float = 300.0
    # RabbitMQ: keep Kanchi's event queue this long after Kanchi disconnects, under a
    # stable name, so a reconnect resumes it. 0 restores a new auto-delete queue per
    # connection.
    event_queue_expires_seconds: float = 3600.0
    # RabbitMQ: the event queue's name (``celeryev.<name>``) instead of one derived from the
    # installation ID; for two installations that share a copied database and its URL.
    event_queue_name: str | None = None
    # A sender clock further ahead of Kanchi's than this is not believed.
    clock_skew_seconds: float = 300.0
    # /api/health reports "degraded" when events wait longer than this to be written.
    health_max_lag_seconds: float = 60.0

    # Events older than this (by their own clock) are taken to have a wrong clock.
    max_event_age_seconds: float = 24 * 3600.0

    @classmethod
    def from_env(cls) -> IngestSettings:
        when_full = os.getenv("KANCHI_INGEST_WHEN_FULL", WHEN_FULL_BLOCK).strip().lower()
        if when_full not in (WHEN_FULL_BLOCK, WHEN_FULL_DROP):
            logger.warning(
                "KANCHI_INGEST_WHEN_FULL=%r is not block or drop; using block", when_full
            )
            when_full = WHEN_FULL_BLOCK
        return cls(
            queue_size=_env_int("KANCHI_INGEST_QUEUE_SIZE", cls.queue_size, minimum=1),
            batch_size=_env_int("KANCHI_INGEST_BATCH_SIZE", cls.batch_size, minimum=1),
            batch_wait_seconds=_env_int(
                "KANCHI_INGEST_BATCH_WAIT_MS", int(cls.batch_wait_seconds * 1000)
            )
            / 1000,
            when_full=when_full,
            max_block_seconds=(
                _env_float("KANCHI_INGEST_MAX_BLOCK_SECONDS", 0.0)
                if os.getenv("KANCHI_INGEST_MAX_BLOCK_SECONDS", "").strip()
                else None
            ),
            event_queue_ttl_seconds=_env_float(
                "KANCHI_EVENT_QUEUE_TTL_SECONDS", cls.event_queue_ttl_seconds, minimum=1.0
            ),
            event_queue_expires_seconds=_env_float(
                "KANCHI_EVENT_QUEUE_EXPIRES_SECONDS", cls.event_queue_expires_seconds
            ),
            event_queue_name=os.getenv("KANCHI_EVENT_QUEUE_NAME", "").strip() or None,
            clock_skew_seconds=_env_float(
                "KANCHI_EVENT_CLOCK_SKEW_SECONDS", cls.clock_skew_seconds
            ),
            health_max_lag_seconds=_env_float(
                "KANCHI_HEALTH_MAX_LAG_SECONDS", cls.health_max_lag_seconds, minimum=1.0
            ),
        )

    def for_broker(self, broker_url: str | None) -> IngestSettings:
        """Fill in the defaults that depend on the broker.

        How long the receiver may wait for room: on RabbitMQ, events wait in Kanchi's
        queue for its message TTL, so up to that long. Redis delivers events by pub/sub
        and closes a subscriber whose output buffer passes its limit (by default 32 MB,
        a few seconds of a heavy burst: measured, under 8 s at 10,000 events/s), losing
        everything buffered without Kanchi being able to count it; there the receiver
        waits 2 s, then keeps reading and drops (and counts) what does not fit. The
        in-memory queue is the real buffer on Redis: raise KANCHI_INGEST_QUEUE_SIZE.
        """
        if self.max_block_seconds is not None:
            return self
        scheme = (broker_url or "").split("://", 1)[0].split("+", 1)[0].lower()
        if scheme in ("amqp", "amqps", "pyamqp"):
            return replace(self, max_block_seconds=self.event_queue_ttl_seconds)
        return replace(self, max_block_seconds=2.0)

    @property
    def max_block(self) -> float:
        return 2.0 if self.max_block_seconds is None else self.max_block_seconds


@dataclass(frozen=True)
class OrphanCheck:
    """Mark a worker's unfinished tasks orphaned, after everything received before."""

    hostname: str
    orphaned_at: datetime


@dataclass(frozen=True)
class WorkerLost:
    """The health monitor found a worker silent: handle it after what is already queued."""

    hostname: str
    detected_at: datetime


CONTROL_ITEMS = (OrphanCheck, WorkerLost)


def is_transient(error: BaseException) -> bool:
    """A database outage, as opposed to something wrong with the batch itself."""
    if isinstance(error, (sa_exc.OperationalError, sa_exc.DisconnectionError, sa_exc.TimeoutError)):
        return True
    if isinstance(error, sa_exc.DBAPIError) and error.connection_invalidated:
        return True
    return isinstance(error, sa_exc.InterfaceError)


def _event_time(item: Any) -> datetime | None:
    stamp = getattr(item, "timestamp", None)
    if isinstance(stamp, datetime):
        return stamp if stamp.tzinfo else stamp.replace(tzinfo=UTC)
    return None


@dataclass
class _Status:
    written: int = 0
    dropped: Counter = field(default_factory=Counter)
    last_commit_at: float | None = None
    last_lag_seconds: float | None = None
    last_batch_size: int = 0
    last_error: str | None = None
    blocked_since: float | None = None


class IngestPipeline:
    """Bounded queue plus one writer thread; see the module docstring."""

    def __init__(
        self,
        process_batch: Callable[[list[Envelope]], int],
        settings: IngestSettings | None = None,
        on_wait: Callable[[], None] | None = None,
    ):
        self.process_batch = process_batch
        self.settings = settings or IngestSettings()
        # Called by a receiver that is waiting for room (outside the queue lock).
        self.on_wait = on_wait
        self._items: deque[Envelope] = deque()
        self._events = 0  # queued items that are not control items
        self._cond = threading.Condition()
        self._closed = False
        self._stopping = False
        self._abort = threading.Event()
        self._overflowing = False
        self._thread: threading.Thread | None = None
        self._status = _Status()
        # Items queued and items done (written, dropped or run), for wait_idle.
        self._submitted = 0
        self._completed = 0
        ingest_metrics.queue_capacity.set(self.settings.queue_size)
        ingest_metrics.queue_depth.set_function(lambda: self._events)
        ingest_metrics.oldest_wait_seconds.set_function(self.oldest_wait_seconds)

    # ------------------------------------------------------------------ lifecycle

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._run, name="kanchi-ingest-writer", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = SHUTDOWN_FLUSH_SECONDS) -> bool:
        """Refuse new events, write what is queued, stop the writer.

        Returns True when everything queued was written. What is left after ``timeout``
        is counted as dropped ("shutdown").
        """
        with self._cond:
            self._closed = True
            self._stopping = True
            shutdown_drops = self._status.dropped["shutdown"]
            self._cond.notify_all()
        thread = self._thread
        if thread is not None:
            thread.join(timeout)
            if thread.is_alive():
                self._abort.set()
                with self._cond:
                    self._cond.notify_all()
                thread.join(5.0)
        with self._cond:
            left = self._events
            self._items.clear()
            self._events = 0
        if left:
            self._drop("shutdown", left)
        lost = self._status.dropped["shutdown"] - shutdown_drops
        if lost:
            logger.error("Ingest stopped with %d events not written", lost)
        return lost == 0 and not (thread is not None and thread.is_alive())

    def is_alive(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    # ------------------------------------------------------------------ producers

    def submit(self, envelope: Envelope) -> bool:
        """Queue an event from the receiver thread; False when it was dropped."""
        settings = self.settings
        with self._cond:
            if self._closed:
                self._drop("shutdown")
                return False
            if self._events < settings.queue_size:
                return self._append(envelope)
            if settings.when_full == WHEN_FULL_DROP or self._overflowing:
                self._drop("queue_full")
                return False
            started = time.monotonic()
            self._status.blocked_since = started
        ingest_metrics.receiver_blocked.set(1)
        logger.warning(
            "Ingest queue full (%d events); the receiver waits for the database",
            settings.queue_size,
        )
        try:
            while True:
                with self._cond:
                    if self._closed:
                        self._drop("shutdown")
                        return False
                    if self._events < settings.queue_size:
                        return self._append(envelope)
                    remaining = started + settings.max_block - time.monotonic()
                    if remaining <= 0:
                        self._overflowing = True
                        self._drop("queue_full")
                        logger.error(
                            "Ingest queue still full after %.0fs; dropping events until "
                            "the database catches up",
                            settings.max_block,
                        )
                        return False
                    self._cond.wait(min(remaining, _WAIT_TICK_SECONDS))
                if self.on_wait is not None:
                    try:
                        self.on_wait()
                    except Exception as exc:  # pylint: disable=broad-except
                        logger.debug("on_wait failed: %s", exc)
        finally:
            with self._cond:
                self._status.blocked_since = None
            ingest_metrics.receiver_blocked.set(0)

    def submit_control(self, item: OrphanCheck | WorkerLost) -> bool:
        """Queue a control item behind everything received so far (never blocks)."""
        with self._cond:
            if self._closed:
                logger.info("Ingest is stopping; %s for %s skipped", type(item).__name__, item)
                return False
            self._items.append(Envelope(item))
            self._submitted += 1
            self._cond.notify_all()
            return True

    def _append(self, envelope: Envelope) -> bool:
        self._items.append(envelope)
        self._submitted += 1
        self._events += 1
        self._overflowing = False
        self._cond.notify_all()
        return True

    def _drop(self, reason: str, count: int = 1) -> None:
        self._status.dropped[reason] += count
        ingest_metrics.events_dropped_total.labels(reason=reason).inc(count)

    def count_dropped(self, reason: str, count: int = 1) -> None:
        """Count events lost before they reached the queue (e.g. undecodable)."""
        with self._cond:
            self._drop(reason, count)

    # ------------------------------------------------------------------ writer

    def _run(self) -> None:
        while True:
            batch = self._next_batch()
            if batch is None:
                return
            try:
                self._write(batch)
            finally:
                with self._cond:
                    self._completed += len(batch)
                    self._cond.notify_all()

    def wait_idle(self, timeout: float = 30.0) -> bool:
        """Wait until everything queued before the call has been handled."""
        deadline = time.monotonic() + timeout
        with self._cond:
            target = self._submitted
            while self._completed < target:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not self.is_alive():
                    return False
                self._cond.wait(min(remaining, 0.5))
            return True

    def _next_batch(self) -> list[Envelope] | None:
        settings = self.settings
        with self._cond:
            while not self._items:
                if self._stopping or self._abort.is_set():
                    return None
                self._cond.wait(0.5)
            if self._abort.is_set():
                return None
            first = self._items.popleft()
            batch = [first]
            if not isinstance(first.item, CONTROL_ITEMS):
                deadline = time.monotonic() + settings.batch_wait_seconds
                while len(batch) < settings.batch_size:
                    if not self._items:
                        remaining = deadline - time.monotonic()
                        if self._stopping or remaining <= 0:
                            break
                        self._cond.wait(remaining)
                        continue
                    if isinstance(self._items[0].item, CONTROL_ITEMS):
                        break
                    batch.append(self._items.popleft())
                self._events -= len(batch)
                # Wake a receiver waiting for room.
                self._cond.notify_all()
            return batch

    def _write(self, batch: list[Envelope]) -> None:
        delay = _RETRY_BASE_SECONDS
        attempts = 0
        while True:
            started = time.monotonic()
            try:
                written = self.process_batch(batch)
            except Exception as exc:  # pylint: disable=broad-except
                attempts += 1
                self._status.last_error = f"{type(exc).__name__}: {exc}"[:500]
                events = self._event_count(batch)
                if is_transient(exc):
                    if self._abort.is_set():
                        self._drop("shutdown", events)
                        return
                    if attempts == 1 or attempts % 10 == 0:
                        logger.warning(
                            "Writing %d events failed (attempt %d), retrying in %.1fs: %s",
                            events,
                            attempts,
                            delay,
                            exc,
                        )
                    self._abort.wait(delay)
                    delay = min(delay * 2, _RETRY_MAX_SECONDS)
                    continue
                if len(batch) > 1:
                    logger.warning(
                        "Writing a batch of %d failed (%s); writing its events one by one",
                        len(batch),
                        exc,
                    )
                    for envelope in batch:
                        self._write([envelope])
                    return
                logger.error(
                    "Dropping %s that cannot be written: %s",
                    type(batch[0].item).__name__,
                    exc,
                    exc_info=True,
                )
                self._drop("write_error", events)
                return
            self._record_commit(batch, written, time.monotonic() - started)
            return

    @staticmethod
    def _event_count(batch: list[Envelope]) -> int:
        return sum(1 for envelope in batch if not isinstance(envelope.item, CONTROL_ITEMS))

    def _record_commit(self, batch: list[Envelope], written: int, duration: float) -> None:
        now = time.time()
        times = [t for t in (_event_time(envelope.item) for envelope in batch) if t is not None]
        status = self._status
        status.written += written
        status.last_commit_at = now
        status.last_batch_size = len(batch)
        status.last_error = None
        ingest_metrics.events_written_total.inc(written)
        if self._event_count(batch):
            ingest_metrics.batch_size.observe(len(batch))
            ingest_metrics.commit_duration_seconds.observe(duration)
        if times:
            lag = max(0.0, now - min(times).timestamp())
            status.last_lag_seconds = lag
            ingest_metrics.lag_seconds.set(lag)
            ingest_metrics.lag_histogram_seconds.observe(lag)

    # ------------------------------------------------------------------ status

    @property
    def depth(self) -> int:
        return self._events

    def receiver_blocked(self) -> bool:
        return self._status.blocked_since is not None

    def oldest_wait_seconds(self) -> float:
        """How long the oldest queued event has waited to be written."""
        with self._cond:
            oldest = next(
                (e.received_at for e in self._items if not isinstance(e.item, CONTROL_ITEMS)),
                None,
            )
        return max(0.0, time.time() - oldest) if oldest is not None else 0.0

    def falling_behind(self) -> str | None:
        """Why ingest is behind, or None when it keeps up."""
        if self._thread is not None and not self.is_alive() and not self._stopping:
            return "writer_stopped"
        if self.receiver_blocked() or self._overflowing:
            return "queue_full"
        if self.oldest_wait_seconds() > self.settings.health_max_lag_seconds:
            return "lagging"
        return None

    def status(self) -> dict[str, Any]:
        status = self._status
        blocked_since = status.blocked_since
        return {
            "queue_depth": self._events,
            "queue_capacity": self.settings.queue_size,
            "oldest_wait_seconds": round(self.oldest_wait_seconds(), 3),
            "lag_seconds": (
                round(status.last_lag_seconds, 3) if status.last_lag_seconds is not None else None
            ),
            "last_commit_at": (
                datetime.fromtimestamp(status.last_commit_at, tz=UTC).isoformat()
                if status.last_commit_at
                else None
            ),
            "last_batch_size": status.last_batch_size,
            "events_written": status.written,
            "events_dropped": dict(status.dropped),
            "receiver_blocked_seconds": (
                round(time.monotonic() - blocked_since, 1) if blocked_since else 0.0
            ),
            "when_full": self.settings.when_full,
            "writer_running": self.is_alive(),
            "last_error": status.last_error,
            "falling_behind": self.falling_behind(),
        }
