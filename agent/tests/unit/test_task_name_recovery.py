"""A nameless task event keeps the name already stored for its task."""

from unittest.mock import Mock

import pytest

from database import Base, DatabaseManager, TaskDailyStatsDB, TaskEventDB, TaskLatestDB
from event_handler import EventHandler
from models import TaskEvent


@pytest.fixture
def handler(tmp_path):
    db = DatabaseManager(f"sqlite:///{tmp_path / 'names.db'}")
    Base.metadata.create_all(db.engine)
    yield EventHandler(db, Mock(), None)
    db.engine.dispose()


def celery_event(task_id, event_type, name=None, **fields):
    payload = {"uuid": task_id, "type": event_type, "hostname": "celery@w1", **fields}
    if name:
        payload["name"] = name
    # The monitor passes None when neither the event nor Celery's State knows the name.
    return TaskEvent.from_celery_event(payload, name)


def test_terminal_event_without_name_keeps_the_stored_name(handler):
    handler.handle_task_event(celery_event("t1", "task-received", name="app.real_name"))
    handler.handle_task_event(celery_event("t1", "task-succeeded", runtime=0.1))

    with handler.db_manager.get_session() as session:
        latest = session.get(TaskLatestDB, "t1")
        latest_type, latest_name = latest.event_type, latest.task_name
        names = {row.task_name for row in session.query(TaskEventDB).filter_by(task_id="t1")}
        stats_names = {row.task_name for row in session.query(TaskDailyStatsDB)}

    assert latest_type == "task-succeeded"
    assert latest_name == "app.real_name"
    assert names == {"app.real_name"}
    assert stats_names == {"app.real_name"}


def test_task_never_seen_with_a_name_stays_unknown(handler):
    handler.handle_task_event(celery_event("t2", "task-succeeded", runtime=0.1))

    with handler.db_manager.get_session() as session:
        assert session.get(TaskLatestDB, "t2").task_name == "unknown"


def test_monitor_uses_the_name_from_the_event_when_state_forgot_it():
    from monitor import CeleryEventMonitor

    monitor = CeleryEventMonitor(broker_url="memory://")
    monitor.state = Mock()
    monitor.state.tasks.get.return_value = None
    received = []
    monitor.set_task_callback(received.append)

    monitor._handle_task_event({"uuid": "t3", "type": "task-succeeded", "hostname": "w"})

    assert received[0].task_name == "unknown"
    monitor._handle_task_event(
        {"uuid": "t4", "type": "task-received", "hostname": "w", "name": "app.x"}
    )
    assert received[1].task_name == "app.x"
