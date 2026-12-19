"""The workflow engine: bounded queue, one worker, guards, shutdown.

Workflows here use a recording test action registered for the test, so they run end to
end through the real engine, executor, action executor and database.
"""

import asyncio
import logging
import os
import time
import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest

from database import Base, DatabaseManager, WorkflowDB, WorkflowExecutionDB
from models import ActionResult, TaskEvent
from services.actions import registry
from services.actions.base import ActionHandler
from services.actions.registry import ActionSpec
from services.workflow_engine import WorkflowEngine
from services.workflow_service import INTERRUPTED_MESSAGE


class RecordingAction(ActionHandler):
    calls: list[dict] = []

    async def execute(self, context, params):
        RecordingAction.calls.append(dict(context))
        if params.get("sleep"):
            await asyncio.sleep(params["sleep"])
        if params.get("block"):
            time.sleep(params["block"])  # ignores cancellation, like a blocking client
        status = "failed" if params.get("fail") else "success"
        return ActionResult(action_type="test.record", status=status, error_message=None)

    def validate_params(self, params):
        return True, ""


@pytest.fixture(autouse=True)
def recording_action(monkeypatch):
    RecordingAction.calls = []
    spec = ActionSpec(
        type="test.record",
        label="Record",
        description="",
        category="test",
        handler=RecordingAction,
    )
    monkeypatch.setitem(registry._BY_TYPE, "test.record", spec)


@pytest.fixture
def db(tmp_path):
    # A file, not :memory:, because the worker thread opens its own connections.
    # KANCHI_TEST_DATABASE_URL runs these tests on PostgreSQL or MySQL instead.
    url = os.environ.get("KANCHI_TEST_DATABASE_URL") or f"sqlite:///{tmp_path / 'engine.db'}"
    manager = DatabaseManager(url)
    Base.metadata.drop_all(manager.engine)
    Base.metadata.create_all(manager.engine)
    yield manager
    Base.metadata.drop_all(manager.engine)
    manager.engine.dispose()


@pytest.fixture
def engine(db):
    engines = []

    def make(**kwargs):
        kwargs.setdefault("poll_seconds", 0.02)
        created = WorkflowEngine(db, **kwargs)
        engines.append(created)
        return created

    yield make
    for created in engines:
        created.stop(timeout=1, cancel_timeout=1)


def add_workflow(db, *, params=None, trigger="task.failed", **columns):
    workflow_id = str(uuid.uuid4())
    with db.get_session() as session:
        session.add(
            WorkflowDB(
                id=workflow_id,
                name=f"wf-{workflow_id[:4]}",
                enabled=True,
                trigger_type=trigger,
                trigger_config={},
                actions=[{"type": "test.record", "params": params or {}}],
                priority=100,
                **columns,
            )
        )
        session.commit()
    return workflow_id


def failed(task_id="t1", root_id=None):
    return TaskEvent(
        task_id=task_id,
        task_name="tasks.pay",
        event_type="task-failed",
        timestamp=datetime.now(UTC),
        root_id=root_id or task_id,
        exception="ValueError('x')",
    )


def executions(db, workflow_id, status=None):
    with db.get_session() as session:
        query = session.query(WorkflowExecutionDB).filter_by(workflow_id=workflow_id)
        if status:
            query = query.filter_by(status=status)
        rows = query.order_by(WorkflowExecutionDB.id).all()
        session.expunge_all()
        return rows


def wait_until(predicate, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


def drain(engine_instance, timeout=5.0):
    assert wait_until(
        lambda: engine_instance._queue.unfinished_tasks == 0 or engine_instance._queue.empty(),
        timeout,
    )
    # The job taken last may still be running.
    assert wait_until(lambda: engine_instance._current is None, timeout)


def send(engine_instance, *events):
    for event in events:
        engine_instance.process_event(event)
    drain(engine_instance)


# ==================== Execution ====================


def test_matching_event_runs_the_action_with_the_full_context(db, engine):
    workflow_id = add_workflow(db)
    e = engine()
    send(e, failed())

    assert len(RecordingAction.calls) == 1
    context = RecordingAction.calls[0]
    assert context["task_id"] == "t1"
    assert context["state"] == "FAILED"
    assert context["workflow_id"] == workflow_id
    rows = executions(db, workflow_id)
    assert [row.status for row in rows] == ["completed"]


def test_events_are_processed_one_at_a_time_in_order(db, engine):
    add_workflow(db, params={"sleep": 0.01})
    e = engine()
    send(e, *[failed(f"t{i}") for i in range(10)])
    assert [call["task_id"] for call in RecordingAction.calls] == [f"t{i}" for i in range(10)]


def test_a_failed_action_fails_the_execution(db, engine):
    workflow_id = add_workflow(db, params={"fail": True})
    send(engine(), failed())
    assert [row.status for row in executions(db, workflow_id)] == ["failed"]


# ==================== Intake ====================


def test_full_queue_drops_counts_and_logs_once_without_blocking(db, engine, caplog):
    add_workflow(db)
    e = engine(queue_size=2)
    caplog.set_level(logging.WARNING, logger="services.workflow_engine")
    with patch.object(e, "_ensure_started"):
        started = time.monotonic()
        for i in range(50):
            e.process_event(failed(f"t{i}"))
        elapsed = time.monotonic() - started

    assert elapsed < 0.5
    assert e.stats()["queued"] == 2
    assert e.stats()["dropped"] == 48
    drops = [r for r in caplog.records if "dropped" in r.getMessage()]
    assert len(drops) == 1


def test_process_event_does_not_wait_for_a_slow_action(db, engine):
    add_workflow(db, params={"sleep": 0.5})
    e = engine()
    started = time.monotonic()
    for i in range(5):
        e.process_event(failed(f"t{i}"))
    assert time.monotonic() - started < 0.2


def test_events_after_stop_are_dropped(db, engine):
    add_workflow(db)
    e = engine()
    e.start()
    e.stop()
    e.process_event(failed())
    assert e.stats()["dropped"] == 1
    assert RecordingAction.calls == []


def test_workflows_written_outside_the_api_are_picked_up(db, engine):
    e = engine(refresh_seconds=0.05)
    e.start()
    assert not e.has_workflows_for("task.failed")
    add_workflow(db)  # as the seed script or another process would
    assert wait_until(lambda: e.has_workflows_for("task.failed"))


# ==================== Shutdown ====================


def test_stop_cancels_a_running_execution_and_marks_it_interrupted(db, engine):
    workflow_id = add_workflow(db, params={"sleep": 30})
    e = engine()
    e.process_event(failed("t1"))
    e.process_event(failed("t2"))  # queued behind the first, never starts
    assert wait_until(lambda: executions(db, workflow_id, "running"))

    started = time.monotonic()
    e.stop(timeout=0.2, cancel_timeout=2)
    assert time.monotonic() - started < 3

    rows = executions(db, workflow_id)
    assert [(row.status, row.error_message) for row in rows] == [("failed", INTERRUPTED_MESSAGE)]
    assert not e._thread.is_alive()
    assert e.stats()["queued"] == 0


def test_stop_marks_an_execution_that_ignores_cancellation(db, engine):
    workflow_id = add_workflow(db, params={"block": 1.5})
    e = engine()
    e.process_event(failed())
    assert wait_until(lambda: executions(db, workflow_id, "running"))

    e.stop(timeout=0.1, cancel_timeout=0.1)

    (row,) = executions(db, workflow_id)
    assert row.status == "failed"
    assert row.error_message == INTERRUPTED_MESSAGE


def test_stop_lets_a_short_execution_finish(db, engine):
    workflow_id = add_workflow(db, params={"sleep": 0.2})
    e = engine()
    e.process_event(failed())
    assert wait_until(lambda: executions(db, workflow_id, "running"))
    e.stop(timeout=3)
    assert [row.status for row in executions(db, workflow_id)] == ["completed"]


def test_start_sweeps_executions_a_crashed_process_left_running(db, engine):
    workflow_id = add_workflow(db)
    with db.get_session() as session:
        for minutes in (60, 1):
            started = datetime.now(UTC) - timedelta(minutes=minutes)
            session.add(
                WorkflowExecutionDB(
                    workflow_id=workflow_id,
                    trigger_type="task.failed",
                    trigger_event={},
                    status="running",
                    triggered_at=started,
                    started_at=started,
                )
            )
        session.commit()

    engine().start()
    assert wait_until(lambda: executions(db, workflow_id, "failed"))
    statuses = sorted(row.status for row in executions(db, workflow_id))
    # The one-minute-old row may belong to a live process; it is left alone.
    assert statuses == ["failed", "running"]


# ==================== Runs reach the browser ====================


def test_every_run_is_announced_as_it_is_recorded_and_when_it_ends(db, engine):
    workflow_id = add_workflow(db, params={"fail": True})
    announced = []
    e = engine()
    e.on_run = announced.append
    send(e, failed("a"))

    assert [(run.workflow_id, run.status) for run in announced] == [
        (workflow_id, "running"),
        (workflow_id, "failed"),
    ]
    assert announced[0].id == announced[1].id == executions(db, workflow_id)[0].id
    assert announced[0].trigger_event["task_id"] == "a"
    assert announced[1].actions_executed[0]["status"] == "failed"


def test_breaker_skips_and_swept_runs_are_announced_too(db, engine):
    workflow_id = breaker_workflow(db, max_executions=1, window=300)
    announced = []
    e = engine()
    e.on_run = announced.append
    send(e, failed("a1", "chain"), failed("a2", "chain"))
    assert [run.status for run in announced] == ["running", "completed", "circuit_open"]

    with db.get_session() as session:
        started = datetime.now(UTC) - timedelta(hours=1)
        session.add(
            WorkflowExecutionDB(
                workflow_id=workflow_id,
                trigger_type="task.failed",
                trigger_event={},
                status="running",
                triggered_at=started,
                started_at=started,
            )
        )
        session.commit()
    e._maintenance()
    assert announced[-1].status == "failed"
    assert announced[-1].error_message == INTERRUPTED_MESSAGE


def test_a_failing_announcement_does_not_stop_the_run(db, engine):
    workflow_id = add_workflow(db)
    e = engine()

    def broken(run):
        raise RuntimeError("no socket")

    e.on_run = broken
    send(e, failed("a"))
    assert [row.status for row in executions(db, workflow_id)] == ["completed"]


# ==================== Guards ====================


def test_cooldown_runs_once_per_period(db, engine):
    workflow_id = add_workflow(db, cooldown_seconds=60)
    send(engine(), failed("a"), failed("b"), failed("c"))
    assert len(executions(db, workflow_id)) == 1
    assert len(RecordingAction.calls) == 1


def test_hourly_limit_counts_executions_that_ran(db, engine):
    workflow_id = add_workflow(db, max_executions_per_hour=2)
    with db.get_session() as session:
        for _ in range(5):  # skips recorded earlier: not executions
            session.add(
                WorkflowExecutionDB(
                    workflow_id=workflow_id,
                    trigger_type="task.failed",
                    trigger_event={},
                    status="circuit_open",
                    triggered_at=datetime.now(UTC),
                )
            )
        session.commit()

    send(engine(), *[failed(f"t{i}") for i in range(5)])
    assert len(RecordingAction.calls) == 2
    assert len(executions(db, workflow_id, "completed")) == 2


def breaker_workflow(db, max_executions=2, window=300):
    return add_workflow(
        db,
        circuit_breaker_config={
            "enabled": True,
            "max_executions": max_executions,
            "window_seconds": window,
            "context_field": "root_id",
        },
    )


def age(db, workflow_id, ids, seconds):
    with db.get_session() as session:
        for row in session.query(WorkflowExecutionDB).filter(WorkflowExecutionDB.id.in_(ids)):
            row.triggered_at = row.triggered_at - timedelta(seconds=seconds)
        session.commit()


def test_breaker_opens_half_opens_and_closes(db, engine):
    workflow_id = breaker_workflow(db, max_executions=2, window=300)
    e = engine()

    # Closed: two executions for the chain.
    send(e, failed("a1", "chain"), failed("a2", "chain"))
    ran = executions(db, workflow_id, "completed")
    assert len(ran) == 2

    # Open: further events for the chain are skipped and recorded; another chain runs.
    send(e, failed("a3", "chain"), failed("a4", "chain"), failed("b1", "other"))
    assert len(executions(db, workflow_id, "circuit_open")) == 2
    assert [c["task_id"] for c in RecordingAction.calls] == ["a1", "a2", "b1"]

    # Half-open: once the oldest execution leaves the window, one more runs, then the
    # breaker is open again. The skips recorded meanwhile do not keep it open.
    age(db, workflow_id, [ran[0].id], 301)
    send(e, failed("a5", "chain"), failed("a6", "chain"))
    assert [c["task_id"] for c in RecordingAction.calls][-1] == "a5"
    assert len(executions(db, workflow_id, "circuit_open")) == 3

    # Closed again when every execution has left the window.
    age(db, workflow_id, [row.id for row in executions(db, workflow_id)], 301)
    send(e, failed("a7", "chain"), failed("a8", "chain"))
    assert [c["task_id"] for c in RecordingAction.calls][-2:] == ["a7", "a8"]


def test_breaker_skips_do_not_extend_the_breaker(db, engine):
    workflow_id = breaker_workflow(db, max_executions=1, window=60)
    e = engine()
    send(e, failed("a1", "chain"))
    # A steady stream of events while open: each is recorded as a skip.
    send(e, *[failed(f"s{i}", "chain") for i in range(5)])
    assert len(executions(db, workflow_id, "circuit_open")) == 5

    age(db, workflow_id, [executions(db, workflow_id, "completed")[0].id], 61)
    send(e, failed("a2", "chain"))
    assert RecordingAction.calls[-1]["task_id"] == "a2"


def test_breaker_counts_failed_executions(db, engine):
    workflow_id = add_workflow(
        db,
        params={"fail": True},
        circuit_breaker_config={"enabled": True, "max_executions": 1, "window_seconds": 60},
    )
    send(engine(), failed("a1", "chain"), failed("a2", "chain"))
    assert [row.status for row in executions(db, workflow_id)] == ["failed", "circuit_open"]


def test_conditions_are_checked_before_guards(db, engine):
    workflow_id = add_workflow(
        db,
        cooldown_seconds=60,
        conditions={
            "operator": "AND",
            "conditions": [{"field": "task_id", "operator": "equals", "value": "wanted"}],
        },
    )
    send(engine(), failed("other"), failed("wanted"))
    assert [c["task_id"] for c in RecordingAction.calls] == ["wanted"]
    assert len(executions(db, workflow_id)) == 1
