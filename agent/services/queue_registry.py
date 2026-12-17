"""What Kanchi knows about queues, in memory: which exist, who consumes them, their history.

Queues become known from four sources:

``config``
    ``KANCHI_QUEUES``: queues to watch even while nobody consumes them and nothing is sent,
    which is exactly when a backlog matters most.
``worker``
    The queues a worker consumes (``inspect().active_queues()``), asked when it comes online
    and refreshed periodically.
``task_sent``
    The ``queue`` of ``task-sent`` events (producers send them with
    ``task_send_sent_event = True``).
``broker``
    Queues the broker itself lists (Redis keeps a kombu binding for every declared queue).

Nothing here is stored in the database: after a restart the registry fills again within one
inspect round and one poll. The number of queues is capped (``max_queues``); queues beyond the
cap are not tracked, and the registry says how many were turned away.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass, field

from services.broker_queues import QueueReading, is_internal_queue

SOURCE_CONFIG = "config"
SOURCE_WORKER = "worker"
SOURCE_TASK_SENT = "task_sent"
SOURCE_BROKER = "broker"
SOURCES = (SOURCE_CONFIG, SOURCE_WORKER, SOURCE_TASK_SENT, SOURCE_BROKER)

# A queue known only from task-sent events and empty is forgotten after this long without one.
TASK_SENT_QUEUE_TTL_SECONDS = 24 * 3600


@dataclass(frozen=True)
class QueueSample:
    at: float  # time.time()
    ready: int | None
    unacked: int | None
    consumers: int | None


@dataclass
class WorkerQueues:
    queues: tuple[str, ...]
    fetched_at: float


@dataclass
class KnownQueue:
    name: str
    sources: set[str] = field(default_factory=set)
    first_seen: float = field(default_factory=time.time)
    last_sent_at: float | None = None
    history: deque[QueueSample] = field(default_factory=deque)
    reading: QueueReading | None = None
    measured_at: float | None = None
    # The oldest waiting message: its task id and when it was sent (task-sent), if known.
    oldest_task_id: str | None = None
    oldest_sent_at: float | None = None


class QueueRegistry:
    def __init__(
        self,
        configured: Iterable[str] = (),
        *,
        max_queues: int = 200,
        history_seconds: float = 1800.0,
        poll_seconds: float = 10.0,
    ):
        self.max_queues = max(1, max_queues)
        self.history_length = max(2, int(history_seconds / max(poll_seconds, 1.0)) + 1)
        self._lock = threading.RLock()
        self._queues: dict[str, KnownQueue] = {}
        self._workers: dict[str, WorkerQueues] = {}
        self.rejected: set[str] = set()
        for name in configured:
            self.add(name, SOURCE_CONFIG)

    # ------------------------------------------------------------------ queues

    def add(self, name: str | None, source: str, at: float | None = None) -> bool:
        """Know ``name`` from ``source``. False when it is not a task queue or over the cap."""
        if not name or is_internal_queue(name):
            return False
        with self._lock:
            queue = self._queues.get(name)
            if queue is None:
                if len(self._queues) >= self.max_queues and source != SOURCE_CONFIG:
                    if len(self.rejected) < 10_000:
                        self.rejected.add(name)
                    return False
                queue = KnownQueue(name=name, history=deque(maxlen=self.history_length))
                self._queues[name] = queue
            queue.sources.add(source)
            if source == SOURCE_TASK_SENT:
                queue.last_sent_at = at if at is not None else time.time()
            return True

    def names(self) -> list[str]:
        with self._lock:
            return sorted(self._queues)

    def get(self, name: str) -> KnownQueue | None:
        with self._lock:
            return self._queues.get(name)

    def queues(self) -> list[KnownQueue]:
        with self._lock:
            return [self._queues[name] for name in sorted(self._queues)]

    def set_broker_queues(self, names: Iterable[str]) -> None:
        """The broker's own list replaces the previous one."""
        listed = set(names)
        with self._lock:
            for queue in self._queues.values():
                if queue.name not in listed:
                    queue.sources.discard(SOURCE_BROKER)
        for name in listed:
            self.add(name, SOURCE_BROKER)
        self._forget_unsourced()

    def record(self, reading: QueueReading, at: float, consumers: int | None) -> QueueSample:
        """Store one poll's reading of a queue in its history."""
        sample = QueueSample(
            at=at, ready=reading.ready, unacked=reading.unacked, consumers=consumers
        )
        with self._lock:
            queue = self._queues.get(reading.name)
            if queue is None:
                return sample
            queue.reading = reading
            queue.measured_at = at
            queue.history.append(sample)
            if not reading.oldest_task_ids:
                queue.oldest_task_id = None
                queue.oldest_sent_at = None
        return sample

    def set_oldest(self, name: str, task_id: str | None, sent_at: float | None) -> None:
        with self._lock:
            queue = self._queues.get(name)
            if queue is not None:
                queue.oldest_task_id = task_id
                queue.oldest_sent_at = sent_at

    def expire(self, now: float) -> list[str]:
        """Forget queues known only from old task-sent events that hold nothing."""
        removed = []
        with self._lock:
            for name, queue in list(self._queues.items()):
                if queue.sources != {SOURCE_TASK_SENT}:
                    continue
                if (
                    queue.last_sent_at is not None
                    and queue.last_sent_at > now - TASK_SENT_QUEUE_TTL_SECONDS
                ):
                    continue
                if queue.reading is not None and (queue.reading.ready or 0) > 0:
                    continue
                del self._queues[name]
                removed.append(name)
        return removed

    def _forget_unsourced(self) -> None:
        with self._lock:
            for name, queue in list(self._queues.items()):
                if not queue.sources:
                    del self._queues[name]

    # ------------------------------------------------------------------ workers

    def set_worker_queues(self, hostname: str, queues: Iterable[str], at: float) -> None:
        names = tuple(sorted({q for q in queues if q and not is_internal_queue(q)}))
        with self._lock:
            self._workers[hostname] = WorkerQueues(queues=names, fetched_at=at)
            for name in names:
                self.add(name, SOURCE_WORKER)
            self._refresh_worker_source()

    def forget_worker(self, hostname: str) -> None:
        with self._lock:
            if self._workers.pop(hostname, None) is not None:
                self._refresh_worker_source()

    def _refresh_worker_source(self) -> None:
        consumed = {q for worker in self._workers.values() for q in worker.queues}
        for queue in self._queues.values():
            if queue.name in consumed:
                queue.sources.add(SOURCE_WORKER)
            else:
                queue.sources.discard(SOURCE_WORKER)
        self._forget_unsourced()

    def worker_queues(self, hostname: str) -> tuple[str, ...] | None:
        """The queues ``hostname`` consumes, or None when Kanchi has not asked it yet."""
        with self._lock:
            worker = self._workers.get(hostname)
            return worker.queues if worker else None

    def worker_fetched_at(self, hostname: str) -> float | None:
        with self._lock:
            worker = self._workers.get(hostname)
            return worker.fetched_at if worker else None

    def workers(self) -> dict[str, tuple[str, ...]]:
        with self._lock:
            return {host: worker.queues for host, worker in self._workers.items()}

    def consumers_of(self, name: str, online: set[str] | None = None) -> list[str]:
        """Workers that consume ``name`` (only those in ``online`` when given)."""
        with self._lock:
            return sorted(
                host
                for host, worker in self._workers.items()
                if name in worker.queues and (online is None or host in online)
            )


def history_change(
    history: Iterable[QueueSample], window_seconds: float, now: float
) -> tuple[int | None, float | None]:
    """(change in ready messages over the window, seconds actually covered).

    Compares the newest sample with the oldest one inside the window. None when there are
    not two samples with a known depth.
    """
    samples = [s for s in history if s.ready is not None and s.at >= now - window_seconds]
    if len(samples) < 2:
        return None, None
    first, last = samples[0], samples[-1]
    assert first.ready is not None and last.ready is not None
    return last.ready - first.ready, last.at - first.at
