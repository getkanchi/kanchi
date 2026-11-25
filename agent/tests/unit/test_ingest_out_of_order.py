"""Out-of-order, duplicate and nameless deliveries end in the state Celery would report.

Each case is fed through the monitor's receiver callbacks into ``process_batch``, once as
a single batch and once one event per batch: the result must not depend on how events
were batched.
"""

from datetime import UTC, datetime
from unittest.mock import patch

import pytest
from sqlalchemy import MetaData, String, text
from sqlalchemy.exc import DBAPIError

from database import (
    TaskDailyStatsDB,
    TaskEventDB,
    TaskLatestDB,
    TaskRegistryDB,
)
from event_handler import EventHandler
from monitor import CeleryEventMonitor
from services.ingest_service import Envelope
from services.task_registry_service import TaskRegistryService
from tests.ingest_scenario import Recorder
from tests.scratch_database import scratch_database

T0 = datetime(2026, 12, 1, 9, 0, tzinfo=UTC).timestamp()


@pytest.fixture
def ingest(tmp_path, monkeypatch):
    monkeypatch.setattr(TaskRegistryService, "_cache", set())
    monkeypatch.setattr(TaskRegistryService, "_cache_initialized", False)
    db = scratch_database(tmp_path, "order")
    recorder = Recorder()
    handler = EventHandler(db, recorder, recorder)
    yield db, handler, recorder
    db.engine.dispose()


def event(event_type, task_id="t1", at=0.0, host="celery@w1", **fields):
    body = {
        "type": event_type,
        "uuid": task_id,
        "hostname": host,
        "timestamp": T0 + at,
        "utcoffset": 0,
        "local_received": T0 + at,
        "clock": 1,
        **fields,
    }
    if event_type == "task-received":
        body.setdefault("name", "app.tasks.charge")
        body.setdefault("args", "('cus_1',)")
        body.setdefault("kwargs", "{'amount': 10}")
    if event_type == "task-succeeded":
        body.setdefault("runtime", 0.5)
        body.setdefault("result", "'ok'")
    return body


def run(handler, events, batched, received_at=None):
    """Feed raw Celery events as the receiver would, all received at ``received_at``
    (default: a second after the last one happened); return what reached the writer."""
    captured = []
    monitor = CeleryEventMonitor(broker_url="memory://")
    monitor.state = monitor.app.events.State()
    if received_at is None:
        received_at = max(body["timestamp"] for body in events) + 1

    class Collect:
        def submit(self, envelope):
            captured.append(envelope)

        receiver_blocked = staticmethod(lambda: False)

    monitor.pipeline = Collect()
    with patch("monitor.time.time", lambda: received_at):
        for body in events:
            monitor._handle_task_event(dict(body))
    if batched:
        handler.process_batch(captured)
    else:
        for envelope in captured:
            handler.process_batch([envelope])
    return captured


def latest(db, task_id="t1"):
    with db.get_session() as session:
        row = session.get(TaskLatestDB, task_id)
        session.expunge(row)
        return row


def events_of(db, task_id="t1"):
    with db.get_session() as session:
        return [
            (row.event_type, row.task_name, row.timestamp)
            for row in session.query(TaskEventDB)
            .filter_by(task_id=task_id)
            .order_by(TaskEventDB.id)
        ]


def stats(db):
    with db.get_session() as session:
        return {
            row.task_name: (row.total_executions, row.succeeded, row.failed, row.pending)
            for row in session.query(TaskDailyStatsDB)
        }


@pytest.fixture(params=[True, False], ids=["one-batch", "one-per-batch"])
def batched(request):
    return request.param


def test_a_late_started_does_not_undo_the_result(ingest, batched):
    db, handler, _ = ingest
    run(
        handler,
        [
            event("task-received", at=0),
            event("task-succeeded", at=2),
            event("task-started", at=1),  # delivered last
        ],
        batched,
    )

    row = latest(db)
    assert (row.event_type, row.timestamp) == (
        "task-succeeded",
        datetime.fromtimestamp(T0 + 2, UTC),
    )
    # History keeps every event at its own time.
    assert [(t, ts) for t, _, ts in events_of(db)] == [
        ("task-received", datetime.fromtimestamp(T0, UTC)),
        ("task-succeeded", datetime.fromtimestamp(T0 + 2, UTC)),
        ("task-started", datetime.fromtimestamp(T0 + 1, UTC)),
    ]


def test_a_late_retried_does_not_undo_the_final_success(ingest, batched):
    db, handler, _ = ingest
    run(
        handler,
        [
            event("task-received", at=0),
            event("task-started", at=1),
            event("task-received", at=3, retries=1),
            event("task-started", at=4),
            event("task-succeeded", at=5),
            event("task-retried", at=2),  # the first attempt's retry, delivered last
        ],
        batched,
    )
    assert latest(db).event_type == "task-succeeded"


def test_a_retry_moves_the_state_forward_again(ingest, batched):
    db, handler, _ = ingest
    run(
        handler,
        [
            event("task-received", at=0),
            event("task-started", at=1),
            event("task-retried", at=2),
            event("task-received", at=3, retries=1),
        ],
        batched,
    )
    assert latest(db).event_type == "task-received"
    assert latest(db).retries == 1


def test_a_duplicate_delivery_is_stored_counted_and_broadcast_once(ingest, batched):
    db, handler, recorder = ingest
    succeeded = event("task-succeeded", at=1)
    run(handler, [event("task-received", at=0), succeeded, dict(succeeded)], batched)

    assert [t for t, _, _ in events_of(db)] == ["task-received", "task-succeeded"]
    assert stats(db) == {"app.tasks.charge": (1, 1, 0, 0)}
    assert [b[1]["event_type"] for b in recorder.broadcasts] == ["task-received", "task-succeeded"]
    assert len(recorder.workflow_events) == 2


def test_a_duplicate_of_the_stored_latest_event_is_dropped_after_a_restart(ingest):
    db, handler, _ = ingest
    received, succeeded = event("task-received", at=0), event("task-succeeded", at=1)
    run(handler, [received, succeeded], batched=True)
    handler.memory = type(handler.memory)()  # a new process remembers nothing

    run(handler, [dict(succeeded)], batched=True)

    assert [t for t, _, _ in events_of(db)] == ["task-received", "task-succeeded"]
    assert stats(db) == {"app.tasks.charge": (1, 1, 0, 0)}


def test_a_nameless_result_before_the_named_received_gets_the_name(ingest, batched):
    db, handler, _ = ingest
    run(
        handler,
        [event("task-succeeded", at=1), event("task-received", at=0)],
        batched,
    )

    row = latest(db)
    assert (row.event_type, row.task_name) == ("task-succeeded", "app.tasks.charge")
    # The received event lost on precedence but still filled in the arguments.
    assert (row.args, row.kwargs) == (["cus_1"], {"amount": 10})
    assert {name for _, name, _ in events_of(db)} == {"app.tasks.charge"}
    with db.get_session() as session:
        assert [r.name for r in session.query(TaskRegistryDB)] == ["app.tasks.charge"]


def test_events_keep_their_own_time_after_a_backlog(ingest):
    db, handler, _ = ingest
    drained_at = T0 + 600  # everything reaches Kanchi ten minutes late, at once
    run(
        handler,
        [event("task-received", at=0), event("task-started", at=1), event("task-failed", at=2)],
        batched=True,
        received_at=drained_at,
    )
    times = [ts for _, _, ts in events_of(db)]
    assert times == [datetime.fromtimestamp(T0 + s, UTC) for s in (0, 1, 2)]


def test_a_worker_clock_far_ahead_falls_back_to_the_receive_time(ingest):
    db, handler, _ = ingest
    from metrics import ingest_metrics

    counter = ingest_metrics.clock_fallback_total.labels(reason="ahead")
    before = counter._value.get()
    body = event("task-received", at=3600)  # a worker clock an hour ahead

    run(handler, [body], batched=True, received_at=T0)

    assert latest(db).timestamp == datetime.fromtimestamp(T0, UTC)
    assert counter._value.get() == before + 1


def test_pending_never_goes_below_zero_within_a_batch(ingest):
    db, handler, _ = ingest
    # A result for a task received on an earlier day, then a new task received.
    run(
        handler,
        [event("task-succeeded", task_id="old", at=0), event("task-received", task_id="new", at=1)],
        batched=True,
    )
    with db.get_session() as session:
        pending = {row.task_name: row.pending for row in session.query(TaskDailyStatsDB)}
    # "old" never had a name; "new" is pending.
    assert pending == {"unknown": 0, "app.tasks.charge": 1}


def test_envelope_without_key_is_never_taken_for_a_duplicate(ingest):
    db, handler, _ = ingest
    from models import TaskEvent

    first = TaskEvent(
        task_id="x",
        task_name="app.x",
        event_type="task-received",
        timestamp=datetime.fromtimestamp(T0, UTC),
    )
    handler.process_batch([Envelope(first)])
    handler.process_batch([Envelope(first.model_copy())])
    assert len(events_of(db, "x")) == 2


def test_stats_land_on_the_day_of_the_event(ingest):
    db, handler, _ = ingest
    midnight = datetime(2026, 12, 2, tzinfo=UTC).timestamp()
    run(
        handler,
        [
            event("task-received", at=midnight - T0 - 1),
            event("task-succeeded", at=midnight - T0 + 1),
        ],
        batched=True,
        received_at=midnight + 60,
    )
    with db.get_session() as session:
        days = {
            row.date.isoformat(): (row.total_executions, row.succeeded)
            for row in session.query(TaskDailyStatsDB)
        }
    assert days == {"2026-12-01": (1, 0), "2026-12-02": (0, 1)}


def _names_and_events(db):
    with db.get_session() as session:
        registry = sorted(row[0] for row in session.query(TaskRegistryDB.name))
        stored = sorted(
            (row.task_id, row.task_name, row.event_type) for row in session.query(TaskEventDB)
        )
    return registry, stored


CASE_EVENTS = [
    event("task-received", task_id="t-upper", at=0, name="app.tasks.SendEmail"),
    event("task-succeeded", task_id="t-upper", at=1),
    event("task-received", task_id="t-lower", at=2, name="app.tasks.sendemail"),
    event("task-succeeded", task_id="t-lower", at=3),
]


def test_task_names_differing_only_in_case_keep_both_tasks_and_every_event(ingest, batched):
    # MySQL's case-insensitive collation made the second name a duplicate key in
    # task_registry, which failed the batch and dropped every event of that task.
    db, handler, _ = ingest
    run(handler, CASE_EVENTS, batched)

    registry, stored = _names_and_events(db)
    assert registry == ["app.tasks.SendEmail", "app.tasks.sendemail"]
    assert stored == [
        ("t-lower", "app.tasks.sendemail", "task-received"),
        ("t-lower", "app.tasks.sendemail", "task-succeeded"),
        ("t-upper", "app.tasks.SendEmail", "task-received"),
        ("t-upper", "app.tasks.SendEmail", "task-succeeded"),
    ]
    assert latest(db, "t-upper").task_name == "app.tasks.SendEmail"
    assert latest(db, "t-lower").task_name == "app.tasks.sendemail"
    assert stats(db) == {"app.tasks.SendEmail": (1, 1, 0, 0), "app.tasks.sendemail": (1, 1, 0, 0)}


# A collation that matches case-insensitively, per database, for the test below.
LOOSE_COLLATION = {
    "sqlite": "NOCASE",
    "mysql": "utf8mb4_0900_ai_ci",
    "postgresql": "kanchi_test_case_insensitive",
}


def _loosen(engine, model, column_name):
    """Recreate ``model``'s (empty) table with a case-insensitive ``column_name``."""
    dialect = engine.dialect.name
    if dialect == "postgresql":
        try:
            with engine.begin() as connection:
                connection.execute(
                    text(
                        "CREATE COLLATION IF NOT EXISTS kanchi_test_case_insensitive "
                        "(provider = icu, locale = 'und-u-ks-level2', deterministic = false)"
                    )
                )
        except DBAPIError:
            pytest.skip("this PostgreSQL has no ICU collations")
    table = model.__table__.to_metadata(MetaData())
    column = table.c[column_name]
    column.type = String(column.type.length, collation=LOOSE_COLLATION[dialect])
    model.__table__.drop(engine)
    table.create(engine)
    return table, model


def test_a_database_that_compares_loosely_still_keeps_every_event(ingest, batched):
    # Whatever the collation, a name or task id the database already holds under another
    # spelling must not fail the batch: the events are what matters.
    db, handler, _ = ingest
    loosened = []
    try:
        for model, column in ((TaskRegistryDB, "name"), (TaskLatestDB, "task_id")):
            loosened.append(_loosen(db.engine, model, column))
        _run_loosely(db, handler, batched)
    finally:
        # Later tests on this database expect the real tables (create_all skips them).
        for table, model in loosened:
            table.drop(db.engine)
            model.__table__.create(db.engine)


def _run_loosely(db, handler, batched):
    events = [
        *CASE_EVENTS,
        event("task-received", task_id="T-UPPER-2", at=4, name="app.tasks.SENDEMAIL"),
        event("task-received", task_id="t-upper-2", at=5, name="app.tasks.SendEmail"),
    ]
    run(handler, events, batched)

    registry, stored = _names_and_events(db)
    assert len(registry) == 1  # the database holds one name for all three spellings
    assert len(stored) == len(events)
