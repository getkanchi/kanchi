"""Datetimes read from the database are aware UTC on SQLite too.

SQLite keeps no offset and returns naive datetimes. Before the UTCDateTime column type,
comparing one with ``datetime.now(UTC)`` raised TypeError: after a workflow's first run its
cooldown check raised, the engine logged and swallowed it, and the workflow never ran again.
"""

from datetime import UTC, datetime, timedelta, timezone

import pytest
from sqlalchemy import DateTime

from database import (
    Base,
    DatabaseManager,
    TaskLatestDB,
    UTCDateTime,
    WorkflowDB,
    WorkflowExecutionDB,
)
from models import CircuitBreakerConfig, TriggerConfig, WorkflowDefinition
from services.workflow_service import WorkflowService


@pytest.fixture
def db(tmp_path):
    # A file database: the in-memory engine of the other unit tests behaves the same,
    # but this is what production runs.
    manager = DatabaseManager(f"sqlite:///{tmp_path / 'utc.db'}")
    Base.metadata.create_all(manager.engine)
    yield manager
    manager.engine.dispose()


def add_workflow(db, **fields):
    with db.get_session() as session:
        session.add(
            WorkflowDB(
                id="w1",
                name="w",
                trigger_type="task.failed",
                actions=[],
                enabled=True,
                **fields,
            )
        )


def test_every_datetime_column_is_utc_aware():
    plain = [
        f"{table.name}.{column.name}"
        for table in Base.metadata.tables.values()
        for column in table.columns
        if isinstance(column.type, DateTime) and not isinstance(column.type, UTCDateTime)
    ]
    assert plain == []


def test_cooldown_check_after_first_run(db):
    add_workflow(db, cooldown_seconds=60, last_executed_at=datetime.now(UTC))

    with db.get_session() as session:
        can_execute, reason = WorkflowService(session).can_execute_workflow("w1")

    assert can_execute is False
    assert reason.startswith("Cooldown active")


def test_cooldown_expires(db):
    add_workflow(db, cooldown_seconds=60, last_executed_at=datetime.now(UTC) - timedelta(hours=1))

    with db.get_session() as session:
        assert WorkflowService(session).can_execute_workflow("w1") == (True, None)


def test_rate_limit_counts_recent_executions(db):
    add_workflow(db, max_executions_per_hour=1)
    with db.get_session() as session:
        session.add(
            WorkflowExecutionDB(
                workflow_id="w1",
                trigger_type="task.failed",
                trigger_event={},
                status="completed",
                triggered_at=datetime.now(UTC) - timedelta(minutes=5),
            )
        )

    with db.get_session() as session:
        can_execute, reason = WorkflowService(session).can_execute_workflow("w1")

    assert can_execute is False
    assert "Rate limit" in reason


def test_circuit_breaker_window(db):
    add_workflow(db)
    workflow = WorkflowDefinition(
        id="w1",
        name="w",
        trigger=TriggerConfig(type="task.failed"),
        actions=[],
        circuit_breaker=CircuitBreakerConfig(enabled=True, max_executions=1, window_seconds=300),
    )
    with db.get_session() as session:
        session.add(
            WorkflowExecutionDB(
                workflow_id="w1",
                trigger_type="task.failed",
                trigger_event={},
                status="completed",
                circuit_breaker_key="root-1",
                triggered_at=datetime.now(UTC) - timedelta(seconds=30),
            )
        )

    with db.get_session() as session:
        state = WorkflowService(session).is_circuit_breaker_open(workflow, {"root_id": "root-1"})

    assert state.is_open is True


def test_execution_duration_is_computed(db):
    add_workflow(db)
    with db.get_session() as session:
        execution_id = WorkflowService(session).record_workflow_execution_start(
            workflow_id="w1", trigger_type="task.failed", trigger_event={}, workflow_snapshot={}
        )
    with db.get_session() as session:
        WorkflowService(session).update_workflow_execution(execution_id, status="completed")
    with db.get_session() as session:
        execution = session.get(WorkflowExecutionDB, execution_id)
        assert execution.status == "completed"
        assert execution.duration_ms is not None
        assert execution.completed_at.tzinfo is not None


def test_non_utc_offset_is_stored_as_the_same_instant(db):
    instant = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
    with db.get_session() as session:
        session.add(
            TaskLatestDB(
                task_id="t1",
                event_id=1,
                event_type="task-sent",
                timestamp=instant.astimezone(timezone(timedelta(hours=2))),
            )
        )

    with db.get_session() as session:
        stored = session.get(TaskLatestDB, "t1").timestamp
        before = instant - timedelta(seconds=1)
        found = (
            session.query(TaskLatestDB)
            .filter(TaskLatestDB.timestamp >= before.astimezone(timezone(timedelta(hours=2))))
            .count()
        )

    assert stored == instant
    assert stored.tzinfo is not None
    assert found == 1
