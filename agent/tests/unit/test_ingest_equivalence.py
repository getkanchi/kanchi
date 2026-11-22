"""Ingest stores the same rows and sends the same broadcasts as the per-event path did.

``tests/fixtures/ingest_in_order_golden.json`` was recorded from the per-event ingest path
(one transaction per event, before the batched writer) by feeding it
``tests.ingest_scenario.in_order_stream()``. That path stamped each event with Kanchi's
receive time; the recording made that equal to the event's own time, which is what a
consumer that keeps up sees, and what ingest now uses.

The stream is replayed one event per transaction (no pipeline) and through the pipeline
in batches of up to 500.
"""

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

import pytest

from event_handler import EventHandler
from ingest_pipeline import IngestPipeline, IngestSettings
from monitor import CeleryEventMonitor
from services.task_registry_service import TaskRegistryService
from services.task_service import TaskService
from tests.ingest_scenario import T0, Recorder, in_order_stream, snapshot_database
from tests.scratch_database import scratch_database

GOLDEN = Path(__file__).resolve().parent.parent / "fixtures" / "ingest_in_order_golden.json"


class ImmediateTimer:
    """Stands in for threading.Timer: runs the function at start(), on this thread."""

    def __init__(self, interval, function, args=()):
        self.function, self.args = function, args
        self.daemon = False

    def start(self):
        self.function(*self.args)


@pytest.fixture
def ingest(tmp_path, monkeypatch):
    # The registry's name cache is per process; this database starts empty.
    monkeypatch.setattr(TaskRegistryService, "_cache", set())
    monkeypatch.setattr(TaskRegistryService, "_cache_initialized", False)
    db = scratch_database(tmp_path, "ingest")
    recorder = Recorder()
    handler = EventHandler(db, recorder, recorder)
    monitor = CeleryEventMonitor(broker_url="memory://")
    monitor.state = monitor.app.events.State()
    # The recording is dated; without this, events over a day old get the receive time.
    monitor.clock = lambda: T0 + 600
    monitor.set_task_callback(handler.handle_task_event)
    monitor.set_worker_callback(handler.handle_worker_event)
    monitor.set_progress_callback(handler.handle_progress_event)
    monitor.set_steps_callback(handler.handle_steps_event)
    yield db, monitor, recorder
    db.engine.dispose()


def feed(db, monitor, steps):
    def retry(original_id, new_id):
        if monitor.pipeline is not None:
            assert monitor.pipeline.wait_idle()
        with db.get_session() as session:
            TaskService(session).create_retry_relationship(original_id, new_id)

    def reset_state():
        monitor.state = monitor.app.events.State()

    actions = {"retry": retry, "reset_state": reset_state}
    with patch("event_handler.threading.Timer", ImmediateTimer):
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
        if monitor.pipeline is not None:
            assert monitor.pipeline.wait_idle()
            # Orphan marking, queued behind the batch that held worker-offline.
            assert monitor.pipeline.wait_idle()


_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?\+00:00$")


def whole_seconds(value):
    """MySQL's DATETIME columns in this schema keep no fraction of a second (it rounds),
    and its FLOAT columns are single precision."""
    if isinstance(value, dict):
        return {key: whole_seconds(item) for key, item in value.items()}
    if isinstance(value, list):
        return [whole_seconds(item) for item in value]
    if isinstance(value, str) and _ISO.match(value):
        stamp = datetime.fromisoformat(value)
        return datetime.fromtimestamp(round(stamp.timestamp()), tz=UTC).isoformat()
    if isinstance(value, float):
        return float(f"{value:.5g}")
    return value


def comparable(db, expected, actual):
    if db.engine.dialect.name in ("mysql", "mariadb"):
        expected, actual = whole_seconds(expected), whole_seconds(actual)
        # Three progress updates within one second: stored rounded to the same second,
        # so "later" cannot be told apart and the first stays the latest (the
        # per-event path did the same on MySQL).
        for side in (expected, actual):
            side["tables"].pop("task_progress_latest")
    return expected, actual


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


def expected_result():
    expected = json.loads(GOLDEN.read_text())
    # Deliberate change: the placeholder name of tasks whose name never arrived is no
    # longer registered as a task called "unknown".
    expected["tables"]["task_registry"] = [
        row for row in expected["tables"]["task_registry"] if row["name"] != "unknown"
    ]
    return expected


def test_in_order_stream_matches_the_recording(ingest):
    db, monitor, recorder = ingest
    feed(db, monitor, in_order_stream())

    expected, actual = comparable(db, expected_result(), result(db, recorder))

    for table, rows in expected["tables"].items():
        assert actual["tables"][table] == rows, table
    assert actual["broadcasts"] == expected["broadcasts"]
    assert actual["workflow_events"] == expected["workflow_events"]


def test_in_order_stream_in_batches_stores_the_same(ingest):
    db, monitor, recorder = ingest
    handler = monitor.task_callback.__self__
    sizes = []

    def process_batch(batch):
        sizes.append(len(batch))
        return handler.process_batch(batch)

    pipeline = IngestPipeline(
        process_batch, IngestSettings(batch_size=500, batch_wait_seconds=0.05)
    )
    handler.pipeline = pipeline
    monitor.set_pipeline(pipeline)
    pipeline.start()
    try:
        feed(db, monitor, in_order_stream())
    finally:
        assert pipeline.stop()

    expected, actual = comparable(db, expected_result(), result(db, recorder))

    assert max(sizes) > 50
    for table, rows in expected["tables"].items():
        assert actual["tables"][table] == rows, table

    # The same broadcasts and workflow dispatches. The order differs in one place only:
    # orphan marking now queues behind the events received during the grace period.
    def key(entry):
        return json.dumps(entry, sort_keys=True)

    assert sorted(map(key, actual["broadcasts"])) == sorted(map(key, expected["broadcasts"]))
    assert sorted(map(key, actual["workflow_events"])) == sorted(
        map(key, expected["workflow_events"])
    )
    task_broadcasts = [b for b in actual["broadcasts"] if b[1]["event_type"] != "task-orphaned"]
    assert task_broadcasts == [
        b for b in expected["broadcasts"] if b[1]["event_type"] != "task-orphaned"
    ]
