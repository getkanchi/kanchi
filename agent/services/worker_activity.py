"""Counts from the events Kanchi receives: throughput per worker and per queue.

Fed on the event receiver's thread (``CeleryEventMonitor``), so every method is a few
dictionary operations under one lock and never raises. Only the ingesting process receives
events, so only it has these numbers; after a restart they start from zero.

Throughput per queue needs to know each task's queue. Only ``task-sent`` names it; later
events of the same task are attributed through a bounded map from task id to queue, and,
when there was no ``task-sent``, to the queue of the worker that ran the task if that worker
consumes exactly one queue (``queue_of_worker``).
"""

from __future__ import annotations

import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from constants import EventType

BUCKET_SECONDS = 60
BUCKETS_KEPT = 16
RATE_WINDOW_MINUTES = 5
TASK_QUEUE_MAP_SIZE = 50_000
TASK_NAMES_PER_QUEUE = 25

FINISHED_EVENTS = frozenset(
    {
        EventType.TASK_SUCCEEDED.value,
        EventType.TASK_FAILED.value,
        EventType.TASK_RETRIED.value,
        EventType.TASK_REVOKED.value,
        "task-rejected",
    }
)


class _Counts:
    """Per-minute counts for the last BUCKETS_KEPT minutes."""

    __slots__ = ("buckets",)

    def __init__(self) -> None:
        self.buckets: dict[int, int] = {}

    def add(self, minute: int) -> None:
        self.buckets[minute] = self.buckets.get(minute, 0) + 1
        if len(self.buckets) > BUCKETS_KEPT:
            for old in sorted(self.buckets)[: len(self.buckets) - BUCKETS_KEPT]:
                del self.buckets[old]

    def total_since(self, minute: int) -> int:
        return sum(count for m, count in self.buckets.items() if m >= minute)


@dataclass
class TaskNameSeen:
    name: str
    count: int = 0
    last_seen: float = 0.0


@dataclass
class _QueueActivity:
    sent: _Counts = field(default_factory=_Counts)
    finished: _Counts = field(default_factory=_Counts)
    names: dict[str, TaskNameSeen] = field(default_factory=dict)


@dataclass
class _WorkerActivity:
    finished: _Counts = field(default_factory=_Counts)


class WorkerActivity:
    def __init__(
        self,
        queue_of_worker: Callable[[str], str | None] | None = None,
        on_queue_seen: Callable[[str, float], None] | None = None,
        clock: Callable[[], float] = time.time,
    ):
        self.queue_of_worker = queue_of_worker
        self.on_queue_seen = on_queue_seen
        self.clock = clock
        self.started_at = clock()
        self._lock = threading.Lock()
        self._task_queue: OrderedDict[str, str] = OrderedDict()
        self._queues: dict[str, _QueueActivity] = {}
        self._workers: dict[str, _WorkerActivity] = {}

    # ------------------------------------------------------------------ feeding

    def observe_task(self, event: Any) -> None:
        """A task event (``models.TaskEvent``) as the receiver built it."""
        try:
            self._observe_task(event)
        except Exception:  # pylint: disable=broad-except
            pass

    def _observe_task(self, event: Any) -> None:
        now = self.clock()
        minute = int(now // BUCKET_SECONDS)
        event_type = event.event_type
        task_id = event.task_id
        queue = event.queue if event_type == EventType.TASK_SENT.value else None
        hostname = event.hostname
        attributed_by_sent = False
        with self._lock:
            if queue:
                self._task_queue[task_id] = queue
                self._task_queue.move_to_end(task_id)
                while len(self._task_queue) > TASK_QUEUE_MAP_SIZE:
                    self._task_queue.popitem(last=False)
                activity = self._queues.setdefault(queue, _QueueActivity())
                activity.sent.add(minute)
                self._note_name(activity, event.task_name, now)
            elif task_id:
                queue = self._task_queue.get(task_id)
                attributed_by_sent = queue is not None
            if not queue and hostname and self.queue_of_worker and event_type != "task-sent":
                queue = self.queue_of_worker(hostname)
            if event_type in FINISHED_EVENTS:
                if hostname:
                    self._workers.setdefault(hostname, _WorkerActivity()).finished.add(minute)
                if queue:
                    self._queues.setdefault(queue, _QueueActivity()).finished.add(minute)
                if task_id and event_type != EventType.TASK_RETRIED.value:
                    self._task_queue.pop(task_id, None)
            elif event_type == EventType.TASK_RECEIVED.value and queue and not attributed_by_sent:
                # Names of tasks sent without task-sent events, attributed by their worker.
                activity = self._queues.setdefault(queue, _QueueActivity())
                self._note_name(activity, event.task_name, now)
        if event_type == EventType.TASK_SENT.value and queue and self.on_queue_seen:
            self.on_queue_seen(queue, now)

    def _note_name(self, activity: _QueueActivity, name: str | None, now: float) -> None:
        if not name:
            return
        seen = activity.names.get(name)
        if seen is None:
            if len(activity.names) >= TASK_NAMES_PER_QUEUE:
                oldest = min(activity.names.values(), key=lambda s: s.last_seen)
                del activity.names[oldest.name]
            seen = activity.names[name] = TaskNameSeen(name=name)
        seen.count += 1
        seen.last_seen = now

    def forget_worker(self, hostname: str) -> None:
        with self._lock:
            self._workers.pop(hostname, None)

    # ------------------------------------------------------------------ reading

    def _rate(self, counts: _Counts, now: float) -> float:
        # The current (partial) minute and the RATE_WINDOW_MINUTES - 1 before it, divided by
        # the time they cover (less right after start).
        since = int(now // BUCKET_SECONDS) - RATE_WINDOW_MINUTES + 1
        window_start = max(since * BUCKET_SECONDS, self.started_at)
        covered = max(now - window_start, 1.0)
        return round(counts.total_since(since) * 60.0 / covered, 2)

    def worker_tasks_per_minute(self, hostname: str) -> float:
        now = self.clock()
        with self._lock:
            worker = self._workers.get(hostname)
            return self._rate(worker.finished, now) if worker else 0.0

    def queue_rates(self, name: str) -> tuple[float, float]:
        """(sent per minute, finished per minute) over the last few minutes."""
        now = self.clock()
        with self._lock:
            activity = self._queues.get(name)
            if activity is None:
                return 0.0, 0.0
            return self._rate(activity.sent, now), self._rate(activity.finished, now)

    def queue_task_names(self, name: str) -> list[TaskNameSeen]:
        with self._lock:
            activity = self._queues.get(name)
            if activity is None:
                return []
            names = [TaskNameSeen(s.name, s.count, s.last_seen) for s in activity.names.values()]
        return sorted(names, key=lambda s: s.last_seen, reverse=True)
