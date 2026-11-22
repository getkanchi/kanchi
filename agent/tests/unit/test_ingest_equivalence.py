"""Ingest stores the same rows and sends the same broadcasts as the per-event path did.

``tests/fixtures/ingest_in_order_golden.json`` was recorded from the per-event ingest path
(one transaction per event, before the batched writer) by feeding it
``tests.ingest_scenario.in_order_stream()``. That path stamped each event with Kanchi's
receive time; the recording made that equal to the event's own time, which is what a
consumer that keeps up sees.
"""

import json
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

import pytest

from database import Base, DatabaseManager
from event_handler import EventHandler
from models import TaskEvent
from monitor import CeleryEventMonitor
from services.task_service import TaskService
from tests.ingest_scenario import Recorder, in_order_stream, snapshot_database

GOLDEN = Path(__file__).resolve().parent.parent / "fixtures" / "ingest_in_order_golden.json"


class ImmediateTimer:
    """Stands in for threading.Timer: runs the function at start(), on this thread."""

    def __init__(self, interval, function, args=()):
        self.function, self.args = function, args
        self.daemon = False

    def start(self):
        self.function(*self.args)


_from_celery_event = TaskEvent.from_celery_event.__func__


def _stamped_with_event_time(cls, event, task_name=None):
    task_event = _from_celery_event(cls, event, task_name)
    task_event.timestamp = datetime.fromtimestamp(event["timestamp"], tz=UTC)
    return task_event


@pytest.fixture
def ingest(tmp_path):
    db = DatabaseManager(f"sqlite:///{tmp_path / 'ingest.db'}")
    Base.metadata.create_all(db.engine)
    recorder = Recorder()
    handler = EventHandler(db, recorder, recorder)
    monitor = CeleryEventMonitor(broker_url="memory://")
    monitor.state = monitor.app.events.State()
    monitor.set_task_callback(handler.handle_task_event)
    monitor.set_worker_callback(handler.handle_worker_event)
    monitor.set_progress_callback(handler.handle_progress_event)
    monitor.set_steps_callback(handler.handle_steps_event)
    yield db, monitor, recorder
    db.engine.dispose()


def feed(db, monitor, steps):
    def retry(original_id, new_id):
        with db.get_session() as session:
            TaskService(session).create_retry_relationship(original_id, new_id)

    def reset_state():
        monitor.state = monitor.app.events.State()

    actions = {"retry": retry, "reset_state": reset_state}
    with (
        patch.object(TaskEvent, "from_celery_event", classmethod(_stamped_with_event_time)),
        patch("event_handler.threading.Timer", ImmediateTimer),
    ):
        for step in steps:
            if step.kind == "task":
                monitor._handle_task_event(dict(step.body))
            elif step.kind == "worker":
                monitor._handle_worker_event(dict(step.body), step.body["type"])
            elif step.kind == "progress":
                monitor._handle_progress_event(dict(step.body))
            elif step.kind == "steps":
                monitor._handle_steps_event(dict(step.body))
            else:
                actions[step.action](*step.args)


def result(db, recorder):
    with db.get_session() as session:
        tables = snapshot_database(session)
    # Round-trip through JSON so tuples and lists compare like the recording.
    return json.loads(
        json.dumps(
            {
                "tables": tables,
                "broadcasts": recorder.broadcasts,
                "workflow_events": recorder.workflow_events,
            },
            sort_keys=True,
        )
    )


def test_in_order_stream_matches_the_recording(ingest):
    db, monitor, recorder = ingest
    feed(db, monitor, in_order_stream())

    expected = json.loads(GOLDEN.read_text())
    actual = result(db, recorder)

    for table, rows in expected["tables"].items():
        assert actual["tables"][table] == rows, table
    assert actual["broadcasts"] == expected["broadcasts"]
    assert actual["workflow_events"] == expected["workflow_events"]
