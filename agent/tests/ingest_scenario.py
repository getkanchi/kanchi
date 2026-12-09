"""A recorded, realistic stream of Celery events and a snapshot of what ingest stores.

Used by tests/unit/test_ingest_equivalence.py. The stream is what a broker delivers in
order: several workers, tasks that succeed, fail, retry (Celery retries keep the task
id), are revoked, are orphaned by a worker going offline, events without a name (Kanchi
joined late, or Celery's State forgot the task across a reconnect), progress and steps
events, a Kanchi retry linking two tasks, heartbeats, and a day boundary.

Every event carries Celery's own ``timestamp`` (an epoch from the sender) and
``utcoffset``, as a worker sends them.
"""

from __future__ import annotations

import json
import random
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import inspect as sa_inspect

from database import (
    RetryRelationshipDB,
    TaskDailyStatsDB,
    TaskEventDB,
    TaskLatestDB,
    TaskProgressDB,
    TaskProgressLatestDB,
    TaskRegistryDB,
    TaskStepsDB,
    WorkerEventDB,
)

# 23:58:00 UTC: the stream crosses midnight, so daily statistics land on two days.
T0 = datetime(2026, 11, 30, 23, 58, 0, tzinfo=UTC).timestamp()

PRODUCER = "producer@web-1"
# What the receiver adds as "local_received": the event reached Kanchi this much later.
RECEIVE_DELAY = 0.01
WORKERS = ("celery@w1", "celery@w2", "celery@w3")


@dataclass
class Step:
    """One delivery from the broker, or an action between deliveries."""

    kind: str  # "task", "worker", "progress", "steps", "action"
    body: dict[str, Any] = field(default_factory=dict)
    action: str | None = None
    args: tuple = ()


def _task(event_type: str, task_id: str, at: float, hostname: str, **fields) -> Step:
    body = {
        "type": event_type,
        "uuid": task_id,
        "hostname": hostname,
        "timestamp": at,
        "utcoffset": 0,
        "local_received": at + RECEIVE_DELAY,
        "pid": 4242,
        "clock": 1,
        **fields,
    }
    return Step("task", body)


def _sent(task_id, at, name, args="(1, 2)", kwargs="{'flag': True}", queue="default", **extra):
    return _task(
        "task-sent",
        task_id,
        at,
        PRODUCER,
        name=name,
        args=args,
        kwargs=kwargs,
        retries=extra.pop("retries", 0),
        eta=None,
        expires=None,
        queue=queue,
        exchange="",
        routing_key=queue,
        root_id=extra.pop("root_id", task_id),
        parent_id=extra.pop("parent_id", None),
        **extra,
    )


def _received(task_id, at, name, host, args="(1, 2)", kwargs="{'flag': True}", retries=0):
    return _task(
        "task-received",
        task_id,
        at,
        host,
        name=name,
        args=args,
        kwargs=kwargs,
        retries=retries,
        eta=None,
        expires=None,
        root_id=task_id,
        parent_id=None,
    )


def _started(task_id, at, host):
    return _task("task-started", task_id, at, host)


def _succeeded(task_id, at, host, runtime, result="'ok'"):
    return _task("task-succeeded", task_id, at, host, result=result, runtime=runtime)


def _failed(task_id, at, host, exc="ValueError('boom')"):
    return _task(
        "task-failed",
        task_id,
        at,
        host,
        exception=exc,
        traceback='Traceback (most recent call last):\n  File "tasks.py"\nValueError: boom',
    )


def _retried(task_id, at, host):
    return _task(
        "task-retried",
        task_id,
        at,
        host,
        exception="ConnectionError('flaky')",
        traceback="Traceback ...\nConnectionError: flaky",
    )


def _revoked(task_id, at, host):
    return _task("task-revoked", task_id, at, host, terminated=False, signum=None, expired=False)


def _worker(event_type: str, host: str, at: float, **fields) -> Step:
    body = {
        "type": event_type,
        "hostname": host,
        "timestamp": at,
        "utcoffset": 0,
        "local_received": at + RECEIVE_DELAY,
        "sw_ident": "py-celery",
        "sw_ver": "5.7.0",
        "sw_sys": "Linux",
        "freq": 2.0,
        "active": fields.pop("active", 0),
        "processed": fields.pop("processed", 0),
        "loadavg": [0.1, 0.2, 0.3],
        **fields,
    }
    return Step("worker", body)


def _progress(task_id, name, at, progress, step_key=None, message=None):
    return Step(
        "progress",
        {
            "type": "kanchi-task-progress",
            "task_id": task_id,
            "task_name": name,
            "progress": progress,
            "step_key": step_key,
            "message": message,
            "meta": {"done": progress},
            "timestamp": at,
            "utcoffset": 0,
            "local_received": at + RECEIVE_DELAY,
            "hostname": "celery@w1",
        },
    )


def _steps(task_id, name, at):
    return Step(
        "steps",
        {
            "type": "kanchi-task-steps",
            "task_id": task_id,
            "task_name": name,
            "steps": [
                {"key": "load", "label": "Load", "order": 1},
                {"key": "transform", "label": "Transform", "order": 2, "total": 10},
            ],
            "timestamp": at,
            "utcoffset": 0,
            "local_received": at + RECEIVE_DELAY,
            "hostname": "celery@w1",
        },
    )


def in_order_stream() -> list[Step]:
    """The recorded stream, in the order the broker delivered it."""
    rng = random.Random(140)
    steps: list[Step] = []
    t = T0

    def tick(seconds=0.05):
        nonlocal t
        t += seconds
        return t

    for host in WORKERS:
        steps.append(_worker("worker-online", host, tick()))

    # A: succeeds on w1, with a sent event from the producer.
    steps += [
        _sent("A", tick(), "app.tasks.add"),
        _received("A", tick(), "app.tasks.add", "celery@w1"),
        _started("A", tick(), "celery@w1"),
        _succeeded("A", tick(0.3), "celery@w1", 0.3, result="3"),
    ]
    # B: fails on w2.
    steps += [
        _sent("B", tick(), "app.tasks.charge", args="('cus_1',)", kwargs="{'amount': 10}"),
        _received(
            "B", tick(), "app.tasks.charge", "celery@w2", args="('cus_1',)", kwargs="{'amount': 10}"
        ),
        _started("B", tick(), "celery@w2"),
        _failed("B", tick(0.2), "celery@w2"),
    ]
    for host in WORKERS:
        steps.append(_worker("worker-heartbeat", host, tick(), active=1, processed=2))

    # C: a Celery retry (same task id): retried, received again with retries=1, succeeds.
    steps += [
        _sent("C", tick(), "app.tasks.fetch", queue="io"),
        _received("C", tick(), "app.tasks.fetch", "celery@w1"),
        _started("C", tick(), "celery@w1"),
        _retried("C", tick(0.1), "celery@w1"),
        _received("C", tick(1.0), "app.tasks.fetch", "celery@w2", retries=1),
        _started("C", tick(), "celery@w2"),
        _succeeded("C", tick(0.4), "celery@w2", 0.4),
    ]
    # D: revoked before it ran.
    steps += [
        _sent("D", tick(), "app.tasks.report", args="()", kwargs="{}"),
        _received("D", tick(), "app.tasks.report", "celery@w2", args="()", kwargs="{}"),
        _revoked("D", tick(), "celery@w2"),
    ]
    # E: starts on w3, which then goes offline: E is orphaned.
    steps += [
        _sent("E", tick(), "app.tasks.resize"),
        _received("E", tick(), "app.tasks.resize", "celery@w3"),
        _started("E", tick(), "celery@w3"),
    ]
    # F: Kanchi joined late: started and succeeded arrive without a name.
    steps += [
        _started("F", tick(), "celery@w1"),
        _succeeded("F", tick(0.2), "celery@w1", 0.2),
    ]
    # G: reports progress and steps.
    steps += [
        _sent("G", tick(), "app.tasks.import_csv"),
        _received("G", tick(), "app.tasks.import_csv", "celery@w1"),
        _steps("G", "app.tasks.import_csv", tick()),
        _started("G", tick(), "celery@w1"),
        _progress("G", "app.tasks.import_csv", tick(), 10.0, "load", "loading"),
        _progress("G", "app.tasks.import_csv", tick(), 50.0, "transform", "halfway"),
        _progress("G", "app.tasks.import_csv", tick(), 100.0, "transform", "done"),
        _succeeded("G", tick(0.5), "celery@w1", 1.5),
    ]
    # H fails; Kanchi retries it as I (a new task id linked by a retry relationship).
    steps += [
        _sent("H", tick(), "app.tasks.charge", args="('cus_2',)", kwargs="{'amount': 5}"),
        _received(
            "H", tick(), "app.tasks.charge", "celery@w2", args="('cus_2',)", kwargs="{'amount': 5}"
        ),
        _started("H", tick(), "celery@w2"),
        _failed("H", tick(0.1), "celery@w2"),
        Step("action", action="retry", args=("H", "I")),
        _sent("I", tick(), "app.tasks.charge", args="('cus_2',)", kwargs="{'amount': 5}"),
        _received(
            "I", tick(), "app.tasks.charge", "celery@w1", args="('cus_2',)", kwargs="{'amount': 5}"
        ),
        _started("I", tick(), "celery@w1"),
        _succeeded("I", tick(0.2), "celery@w1", 0.2),
    ]
    # J: received with a name; Celery's State is then rebuilt (a reconnect), so its
    # terminal event arrives nameless and the stored name is recovered.
    steps += [
        _received("J", tick(), "app.tasks.long", "celery@w2"),
        _started("J", tick(), "celery@w2"),
        Step("action", action="reset_state"),
        _succeeded("J", tick(0.3), "celery@w2", 7.25),
    ]

    # Filler traffic on w1 and w2, crossing midnight.
    names = ["app.tasks.add", "app.tasks.send_email", "app.tasks.resize", "app.tasks.sync"]
    for i in range(24):
        task_id = f"K{i:02d}"
        name = names[i % len(names)]
        host = WORKERS[i % 2]
        steps.append(_sent(task_id, tick(), name, args=f"({i},)", kwargs="{}"))
        steps.append(_received(task_id, tick(), name, host, args=f"({i},)", kwargs="{}"))
        steps.append(_started(task_id, tick(), host))
        if i % 7 == 3:
            steps.append(_failed(task_id, tick(rng.uniform(0.05, 0.5)), host))
        else:
            runtime = round(rng.uniform(0.05, 2.0), 3)
            steps.append(_succeeded(task_id, tick(runtime), host, runtime))
        if i == 11:
            t = T0 + 125.0  # past midnight
            for host_ in WORKERS:
                steps.append(_worker("worker-heartbeat", host_, tick(), active=0, processed=9))

    # w3 goes offline with E still running.
    steps.append(_worker("worker-offline", "celery@w3", tick()))
    # L: sent and received, still waiting in w1's prefetch at the end.
    steps += [
        _sent("L", tick(), "app.tasks.sync", args="(99,)", kwargs="{}"),
        _received("L", tick(), "app.tasks.sync", "celery@w1", args="(99,)", kwargs="{}"),
    ]
    for host in WORKERS[:2]:
        steps.append(_worker("worker-heartbeat", host, tick(), active=0, processed=20))
    return steps


# ---------------------------------------------------------------------------
# Snapshot
# ---------------------------------------------------------------------------

_DROP = {
    TaskEventDB: {"id"},
    TaskLatestDB: set(),
    TaskDailyStatsDB: {"id", "created_at", "updated_at"},
    TaskRegistryDB: {"id", "created_at", "updated_at", "first_seen", "last_seen"},
    TaskProgressDB: {"id"},
    TaskProgressLatestDB: set(),
    TaskStepsDB: set(),
    WorkerEventDB: {"id"},
    RetryRelationshipDB: {"id", "created_at", "updated_at"},
}

# Columns stamped with Kanchi's own clock when a task is found orphaned.
_NOW_STAMPED = {"orphaned_at"}


def _plain(value: Any) -> Any:
    if isinstance(value, datetime):
        value = value if value.tzinfo else value.replace(tzinfo=UTC)
        return value.astimezone(UTC).isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float):
        return round(value, 6)
    return value


def _row(model, obj, event_index: dict[int, int]) -> dict[str, Any]:
    row = {}
    for column in sa_inspect(model).columns:
        name = column.key
        if name in _DROP[model]:
            continue
        value = getattr(obj, name)
        if name == "event_id":
            value = event_index.get(value, f"missing:{value}")
        elif name in _NOW_STAMPED and value is not None:
            value = "<set>"
        row[name] = _plain(value)
    return row


def snapshot_database(session) -> dict[str, list[dict[str, Any]]]:
    """Every row ingest writes, without ids and wall-clock stamps, in a stable order."""
    events = session.query(TaskEventDB).order_by(TaskEventDB.id).all()
    event_index = {event.id: position for position, event in enumerate(events)}
    order = {
        TaskEventDB: (TaskEventDB.id,),
        TaskLatestDB: (TaskLatestDB.task_id,),
        TaskDailyStatsDB: (TaskDailyStatsDB.date, TaskDailyStatsDB.task_name),
        TaskRegistryDB: (TaskRegistryDB.name,),
        TaskProgressDB: (TaskProgressDB.id,),
        TaskProgressLatestDB: (TaskProgressLatestDB.task_id,),
        TaskStepsDB: (TaskStepsDB.task_id,),
        WorkerEventDB: (WorkerEventDB.id,),
        RetryRelationshipDB: (RetryRelationshipDB.task_id,),
    }
    return {
        model.__tablename__: [
            _row(model, obj, event_index) for obj in session.query(model).order_by(*columns).all()
        ]
        for model, columns in order.items()
    }


def _event_json(event) -> dict[str, Any]:
    data = json.loads(event.model_dump_json())
    if data.get("event_type") == "task-orphaned":
        # Stamped with Kanchi's clock when the worker was found gone.
        data["timestamp"] = "<set>"
    if data.get("orphaned_at") is not None:
        data["orphaned_at"] = "<set>"
    return data


class Recorder:
    """Stands in for the ConnectionManager and the workflow engine; records what they get."""

    def __init__(self):
        self.broadcasts: list[tuple[str, dict[str, Any]]] = []
        self.workflow_events: list[dict[str, Any]] = []

    def queue_broadcast(self, event):
        self.broadcasts.append(("task", _event_json(event)))

    def queue_worker_broadcast(self, event):
        self.broadcasts.append(("worker", _event_json(event)))

    def queue_progress_broadcast(self, event):
        self.broadcasts.append(("progress", _event_json(event)))

    def process_event(self, event):
        data = _event_json(event)
        self.workflow_events.append(
            {
                "event_type": data.get("event_type"),
                "id": data.get("task_id") or data.get("hostname"),
                "task_name": data.get("task_name"),
            }
        )


def run_actions(step: Step, actions: dict[str, Callable[..., None]]) -> None:
    actions[step.action](*step.args)
