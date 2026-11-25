"""Write a batch of Celery events in one transaction.

The caller (``EventHandler.process_batch``) opens the session, calls ``write`` and
commits; nothing here commits. Per batch this costs a handful of statements whatever its
size: one read of the stored latest state of the batch's tasks, one multi-row insert of
events, the latest-state rows written once per task, the daily statistics as one
increment per task and day, and the task registry touched at most once a minute per name.

What each task event goes through, in arrival order, is what the per-event path did:
name recovery, retry-chain enrichment, inheriting queue, routing key and arguments from
the task's earlier events, payload truncation warnings. What changed: the latest state of
a task follows Celery's state precedence instead of the last arrival, a duplicate
delivery is dropped instead of counted twice, and a placeholder name ("unknown") is
neither registered as a task nor kept once the real name is known.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import OrderedDict
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import bindparam, or_, select, update
from sqlalchemy.orm import Session

from constants import EventType
from database import TaskEventDB, TaskLatestDB, as_utc, insert_ignoring_duplicates
from ingest_rules import supersedes
from models import TaskEvent, TaskProgressEvent, TaskStepsEvent, WorkerEvent
from services.daily_stats_service import DailyStatsService
from services.progress_service import ProgressService
from services.task_registry_service import TaskRegistryService
from services.task_service import PLACEHOLDER_TASK_NAMES, TaskService, is_placeholder_task_name
from services.worker_service import WorkerService
from utils.task_payload import decode_args, decode_kwargs

logger = logging.getLogger(__name__)

# Rows per IN (...) list: keeps every statement under SQLite's and the drivers'
# parameter limits.
_CHUNK = 500

# Columns of task_latest written from the winning event. resolved, resolved_at and
# resolved_by belong to the resolve action and are left alone on update.
_LATEST_FROM_EVENT = (
    "event_id",
    "task_name",
    "event_type",
    "timestamp",
    "hostname",
    "worker_name",
    "queue",
    "exchange",
    "routing_key",
    "root_id",
    "parent_id",
    "args",
    "kwargs",
    "retries",
    "eta",
    "expires",
    "result",
    "runtime",
    "exception",
    "traceback",
    "retry_of",
    "retried_by",
    "is_retry",
    "has_retries",
    "retry_count",
    "is_orphan",
    "orphaned_at",
)

# Fields a losing event may fill in when the winner lacks them (Celery's merge rule:
# task-received's name and arguments are kept even when it arrives after the result).
_FILLABLE = ("task_name", "args", "kwargs", "queue", "routing_key", "root_id", "parent_id")


@dataclass(slots=True)
class Envelope:
    """One item on its way from the receiver to the database."""

    item: Any
    # time.time() when Kanchi received it.
    received_at: float = field(default_factory=time.time)
    # Identifies a duplicate delivery of the same task event; None when unknown.
    key: tuple | None = None


class IngestMemory:
    """What the writer remembers between batches: recent events and registry refreshes."""

    def __init__(self, max_keys: int = 100_000, registry_touch_seconds: float = 60.0):
        self.max_keys = max_keys
        self.registry_touch_seconds = registry_touch_seconds
        self._keys: OrderedDict[tuple, None] = OrderedDict()
        self._touched: dict[str, float] = {}
        self._lock = threading.Lock()

    def seen(self, key: tuple) -> bool:
        with self._lock:
            return key in self._keys

    def remember(self, keys: Iterable[tuple]) -> None:
        with self._lock:
            for key in keys:
                self._keys[key] = None
                self._keys.move_to_end(key)
            while len(self._keys) > self.max_keys:
                self._keys.popitem(last=False)

    def due_for_touch(self, names: Iterable[str], now: float) -> set[str]:
        with self._lock:
            return {
                name
                for name in names
                if now - self._touched.get(name, float("-inf")) >= self.registry_touch_seconds
            }

    def touched(self, names: Iterable[str], now: float) -> None:
        with self._lock:
            for name in names:
                self._touched[name] = now


@dataclass
class IngestResult:
    """What a committed batch changed, for the steps that must wait for the commit."""

    task_envelopes: list[Envelope] = field(default_factory=list)
    duplicates: list[Envelope] = field(default_factory=list)
    new_task_names: set[str] = field(default_factory=set)
    touched_task_names: set[str] = field(default_factory=set)


def _chunks(values: list, size: int = _CHUNK):
    for start in range(0, len(values), size):
        yield values[start : start + size]


def _route_known(routing_key: str | None, queue: str | None) -> bool:
    """The per-event path's filter for an event worth inheriting routing from."""
    return queue is not None or (routing_key is not None and routing_key != "default")


@dataclass(slots=True)
class _Stored:
    """The stored latest state of a task, as far as the writer needs it."""

    task_id: str
    event_type: str
    timestamp: Any
    hostname: str | None
    task_name: str | None
    queue: str | None
    routing_key: str | None
    root_id: str | None
    parent_id: str | None
    args: Any
    kwargs: Any


class IngestService:
    """Writes one batch of events into an open session; the caller commits."""

    def __init__(self, session: Session, memory: IngestMemory):
        self.session = session
        self.memory = memory
        self.tasks = TaskService(session)

    def write(
        self,
        task_envelopes: list[Envelope],
        progress_events: list[TaskProgressEvent],
        steps_events: list[TaskStepsEvent],
        worker_transitions: list[WorkerEvent],
    ) -> IngestResult:
        result = IngestResult()
        if task_envelopes:
            self._write_task_events(task_envelopes, result)
        if progress_events:
            ProgressService(self.session).save_progress_events(progress_events)
        if steps_events:
            ProgressService(self.session).save_steps_events(steps_events)
        if worker_transitions:
            WorkerService(self.session).save_worker_events(worker_transitions)
        return result

    # ------------------------------------------------------------------ task events

    def _write_task_events(self, envelopes: list[Envelope], result: IngestResult) -> None:
        stored = self._load_latest({env.item.task_id for env in envelopes if env.item.task_id})

        fresh = self._drop_duplicates(envelopes, stored, result)
        if not fresh:
            return
        events: list[TaskEvent] = [env.item for env in fresh]

        renamed = self._recover_names(events, stored)
        self._register_names(events, result)
        self.tasks._bulk_enrich_with_retry_info(events)
        rows = self._inherit_and_build_rows(events, stored)

        self._insert_events(rows)

        self._write_latest(events, rows, stored, renamed)
        DailyStatsService(self.session).apply_events(events)
        result.task_envelopes = fresh

    def _insert_events(self, rows: list[dict[str, Any]]) -> None:
        """Insert the events in arrival order and put each one's id into its row.

        PostgreSQL: one INSERT ... RETURNING per chunk, ids in parameter order.
        SQLite and MySQL: one multi-row INSERT per chunk, then the chunk's ids read
        back (SQLAlchemy would insert row by row to get ordered ids there). Only the
        ingest writer inserts events, so the last ids are this chunk's; that is checked
        against the rows, and a mismatch fails the batch, which is then written one
        event at a time, where the driver reports each id.
        """
        table = TaskEventDB.__table__
        dialect = self.session.get_bind().dialect
        for chunk in _chunks(rows):
            if len(chunk) == 1:
                result = self.session.execute(table.insert(), chunk[0])
                chunk[0]["id"] = result.inserted_primary_key[0]  # type: ignore[attr-defined]
            elif dialect.name == "postgresql":
                statement = table.insert().returning(table.c.id, sort_by_parameter_order=True)
                ids = self.session.execute(statement, chunk).scalars().all()
                for row, event_id in zip(chunk, ids, strict=True):
                    row["id"] = event_id
            else:
                self.session.execute(table.insert(), chunk)
                inserted = self.session.execute(
                    select(table.c.id, table.c.task_id, table.c.event_type)
                    .order_by(table.c.id.desc())
                    .limit(len(chunk))
                ).all()[::-1]
                if [(r.task_id, r.event_type) for r in inserted] != [
                    (row["task_id"], row["event_type"]) for row in chunk
                ]:
                    raise RuntimeError("Inserted events and their ids do not line up")
                for row, stored in zip(chunk, inserted, strict=True):
                    row["id"] = stored.id

    def _load_latest(self, task_ids: set[str]) -> dict[str, _Stored]:
        table = TaskLatestDB.__table__
        columns = [table.c[name] for name in _Stored.__slots__]
        stored: dict[str, _Stored] = {}
        for chunk in _chunks(sorted(task_ids)):
            for row in self.session.execute(select(*columns).where(table.c.task_id.in_(chunk))):
                stored[row.task_id] = _Stored(*row)
        return stored

    def _drop_duplicates(
        self, envelopes: list[Envelope], stored: dict[str, _Stored], result: IngestResult
    ) -> list[Envelope]:
        """Drop a second delivery of a task event: same task, type, sender and time."""
        fresh, keys = [], set()
        for env in envelopes:
            event = env.item
            latest = stored.get(event.task_id)
            duplicate = env.key is not None and (
                env.key in keys
                or self.memory.seen(env.key)
                or (
                    latest is not None
                    and latest.event_type == event.event_type
                    and latest.hostname == event.hostname
                    and as_utc(latest.timestamp) == as_utc(event.timestamp)
                )
            )
            if duplicate:
                result.duplicates.append(env)
                continue
            if env.key is not None:
                keys.add(env.key)
            fresh.append(env)
        return fresh

    def _recover_names(self, events: list[TaskEvent], stored: dict[str, _Stored]) -> set[str]:
        """Give nameless events their task's name; return tasks whose stored name was a
        placeholder and is now known.

        Only task-sent and task-received carry the name, and Celery's State forgets it
        across reconnects. The name comes from any event of the batch that has it, else
        from the stored latest state, else from any stored event of the task.
        """
        known: dict[str, str] = {}
        for event in events:
            if not is_placeholder_task_name(event.task_name):
                known.setdefault(event.task_id, event.task_name)

        missing = {
            event.task_id
            for event in events
            if is_placeholder_task_name(event.task_name)
            and event.task_id
            and event.task_id not in known
        }
        for task_id in list(missing):
            latest = stored.get(task_id)
            if (
                latest is not None
                and latest.task_name
                and not is_placeholder_task_name(latest.task_name)
            ):
                known[task_id] = latest.task_name
                missing.discard(task_id)
        for chunk in _chunks(sorted(missing)):
            rows: Any = self.session.execute(
                select(TaskEventDB.task_id, TaskEventDB.task_name)
                .where(
                    TaskEventDB.task_id.in_(chunk),
                    TaskEventDB.task_name.isnot(None),
                    TaskEventDB.task_name.notin_(PLACEHOLDER_TASK_NAMES),
                )
                .distinct()
            )
            for task_id, name in rows:
                known.setdefault(task_id, name)

        for event in events:
            if is_placeholder_task_name(event.task_name) and event.task_id in known:
                event.task_name = known[event.task_id]

        return {
            task_id
            for task_id, latest in stored.items()
            if is_placeholder_task_name(latest.task_name) and task_id in known
        }

    def _register_names(self, events: list[TaskEvent], result: IngestResult) -> None:
        names = {
            event.task_name for event in events if not is_placeholder_task_name(event.task_name)
        }
        if not names:
            return
        now = time.monotonic()
        touch = self.memory.due_for_touch(names, now)
        registry = TaskRegistryService(self.session)
        result.new_task_names = registry.record_seen_tasks(names, touch)
        result.touched_task_names = touch | result.new_task_names

    def _inherit_and_build_rows(
        self, events: list[TaskEvent], stored: dict[str, _Stored]
    ) -> list[dict[str, Any]]:
        """Fill routing and arguments from the task's earlier events; build the rows.

        Earlier events are those of the batch that came before, then the stored latest
        state (which itself holds what earlier events carried). Arguments prefer those
        of a task-received event, as the per-event path did.
        """
        routes: dict[str, tuple[str | None, str | None]] = {}
        args_seen: dict[str, tuple[Any, bool]] = {}
        kwargs_seen: dict[str, tuple[Any, bool]] = {}
        for task_id, latest in stored.items():
            if _route_known(latest.routing_key, latest.queue):
                routes[task_id] = (latest.routing_key, latest.queue)
            from_received = latest.event_type != EventType.TASK_SENT.value
            if not self.tasks._args_are_empty(latest.args):
                args_seen[task_id] = (latest.args, from_received)
            if not self.tasks._kwargs_are_empty(latest.kwargs):
                kwargs_seen[task_id] = (latest.kwargs, from_received)

        rows = []
        for event in events:
            task_id = event.task_id
            routing_key, queue = event.routing_key, event.queue
            routing_key_missing = not routing_key or routing_key == "default"
            queue_missing = not queue or queue == "default"
            if (routing_key_missing or queue_missing) and task_id in routes:
                known_key, known_queue = routes[task_id]
                if routing_key_missing and known_key:
                    routing_key = known_key
                if queue_missing and known_queue:
                    queue = known_queue
            if _route_known(routing_key, queue):
                routes[task_id] = (routing_key, queue)

            is_received = event.event_type == EventType.TASK_RECEIVED.value
            args = decode_args(event.args).value
            kwargs = decode_kwargs(event.kwargs).value
            args = self._inherit(task_id, args, self.tasks._args_are_empty, args_seen, is_received)
            kwargs = self._inherit(
                task_id, kwargs, self.tasks._kwargs_are_empty, kwargs_seen, is_received
            )
            self.tasks._log_payload_truncation(event, args, kwargs, event.result)

            # The broadcast and the workflows get the event as stored.
            event.routing_key = routing_key
            event.queue = queue
            event.args = args
            event.kwargs = kwargs
            rows.append(self.tasks._task_event_row(event, routing_key, queue, args, kwargs))
        return rows

    @staticmethod
    def _inherit(task_id, value, is_empty, seen: dict, is_received: bool):
        if is_empty(value):
            known = seen.get(task_id)
            return known[0] if known is not None else value
        known = seen.get(task_id)
        if known is None or (is_received and not known[1]):
            seen[task_id] = (value, is_received)
        return value

    def _write_latest(
        self,
        events: list[TaskEvent],
        rows: list[dict[str, Any]],
        stored: dict[str, _Stored],
        renamed: set[str],
    ) -> None:
        """Advance task_latest once per task, by Celery's state precedence."""
        per_task: dict[str, list[tuple[TaskEvent, dict[str, Any]]]] = {}
        for event, row in zip(events, rows, strict=True):
            per_task.setdefault(event.task_id, []).append((event, row))

        inserts: list[dict[str, Any]] = []
        updates: list[dict[str, Any]] = []
        fills: list[tuple[str, dict[str, Any]]] = []
        for task_id, entries in per_task.items():
            latest = stored.get(task_id)
            current_type = latest.event_type if latest else None
            current_time = as_utc(latest.timestamp) if latest else None
            winner: dict[str, Any] | None = None
            for event, row in entries:
                event_time = as_utc(event.timestamp) or event.timestamp
                if supersedes(event.event_type, event_time, current_type, current_time):
                    winner, current_type, current_time = row, event.event_type, event_time

            losers = [row for _, row in entries if row is not winner]
            if winner is not None:
                data = self._latest_data(winner)
                self._fill(data, losers)
                if latest is None:
                    inserts.append(
                        {"task_id": task_id, **data, "resolved": False, "resolved_at": None}
                    )
                else:
                    updates.append({"k_task_id": task_id, **{f"v_{k}": v for k, v in data.items()}})
            else:
                current = {name: getattr(latest, name) for name in _FILLABLE}
                changed = self._fill(current, losers)
                if changed:
                    fills.append((task_id, {name: current[name] for name in changed}))

        table = TaskLatestDB.__table__
        if inserts:
            # A task the lookup missed but the database already holds (task ids differing
            # only in case, under a case-insensitive collation) keeps its row; failing
            # here would fail the batch and lose its events.
            dialect_name = self.session.get_bind().dialect.name
            self.session.execute(
                insert_ignoring_duplicates(table, dialect_name, ["task_id"]), inserts
            )
        if updates:
            statement = (
                update(table)
                .where(table.c.task_id == bindparam("k_task_id"))
                .values({name: bindparam(f"v_{name}") for name in _LATEST_FROM_EVENT})
            )
            self.session.execute(statement, updates)
        for task_id, values in fills:
            self.session.execute(update(table).where(table.c.task_id == task_id).values(values))

        # A task stored as "unknown" whose name is now known: rename its stored events.
        for task_id in renamed:
            name = next((e.task_name for e, _ in per_task.get(task_id, []) if e.task_name), None)
            if is_placeholder_task_name(name):
                continue
            self.session.execute(
                update(TaskEventDB.__table__)
                .where(
                    TaskEventDB.__table__.c.task_id == task_id,
                    or_(
                        TaskEventDB.__table__.c.task_name.is_(None),
                        TaskEventDB.__table__.c.task_name.in_(PLACEHOLDER_TASK_NAMES),
                    ),
                )
                .values(task_name=name)
            )
            self.session.execute(
                update(TaskLatestDB.__table__)
                .where(TaskLatestDB.__table__.c.task_id == task_id)
                .values(task_name=name)
            )

    def _fill(self, data: dict[str, Any], donors: list[dict[str, Any]]) -> list[str]:
        """Fill missing fields of ``data`` from ``donors``; return the names filled."""
        changed = []
        for name in _FILLABLE:
            if not self._missing(name, data.get(name)):
                continue
            for donor in donors:
                value = donor[name]
                if not self._missing(name, value):
                    data[name] = value
                    changed.append(name)
                    break
        return changed

    def _missing(self, name: str, value: Any) -> bool:
        if name == "task_name":
            return is_placeholder_task_name(value)
        if name == "args":
            return self.tasks._args_are_empty(value)
        if name == "kwargs":
            return self.tasks._kwargs_are_empty(value)
        if name in ("queue", "routing_key"):
            return not value or value == "default"
        return value is None

    @staticmethod
    def _latest_data(row: dict[str, Any]) -> dict[str, Any]:
        data = {name: row[name] for name in _LATEST_FROM_EVENT if name != "event_id"}
        data["event_id"] = row["id"]
        data["timestamp"] = as_utc(row["timestamp"])
        data["orphaned_at"] = as_utc(row["orphaned_at"])
        return data
