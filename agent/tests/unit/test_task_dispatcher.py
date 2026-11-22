"""The dispatcher's queue, identity, header and lineage rules (services/task_dispatcher.py)."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from database import (
    RetryRelationshipDB,
    TaskActionDB,
    TaskActionItemDB,
    TaskEventDB,
    TaskRerunRelationshipDB,
)
from services.task_dispatcher import (
    UNKNOWN_QUEUE_NOTE,
    RerunSourceReader,
    TaskDispatcher,
)
from services.task_lineage import LineageKind, LineageLink, TaskLineage
from tests.base import DatabaseTestCase
from tests.dispatch import fake_dispatcher
from utils.task_payload import PayloadError

BASE = datetime(2024, 1, 1, 12, 0, 0, tzinfo=UTC)


def event(task_id, event_type="task-failed", offset=0, **fields):
    defaults = {
        "task_name": "tasks.example",
        "timestamp": BASE + timedelta(seconds=offset),
        "hostname": "worker1",
        "routing_key": "default",
        "exchange": "",
        "args": "(1,)",
        "kwargs": "{}",
    }
    return TaskEventDB(task_id=task_id, event_type=event_type, **{**defaults, **fields})


def action(action_id):
    """The action row that items and rerun links point at; PostgreSQL and MySQL enforce the key."""
    return TaskActionDB(id=action_id, action_type="rerun", status="completed", original_task_ids=[])


def kanchi_rerun(original, rerun, queue):
    action_id = f"action-{rerun}"
    return [
        action(action_id),
        TaskRerunRelationshipDB(original_task_id=original, rerun_task_id=rerun),
        TaskActionItemDB(
            action_id=action_id,
            original_task_id=original,
            outcome="created",
            rerun_task_id=rerun,
            target_queue=queue,
        ),
    ]


# (situation, stored rows, task to send, expected send options, expected queue_source)
ROUTING_CASES = [
    (
        "queue from the task-sent event",
        [
            event("t", "task-sent", queue="critical", routing_key="critical"),
            event("t", offset=1),
        ],
        "t",
        {"queue": "critical"},
        "task_sent_event",
    ),
    (
        "queue copied onto a later event",
        [event("t", queue="emails", routing_key="emails")],
        "t",
        {"queue": "emails"},
        "task_sent_event",
    ),
    (
        "routing key and exchange without a queue",
        [event("t", "task-sent", exchange="tasks", routing_key="reports.daily")],
        "t",
        {"exchange": "tasks", "routing_key": "reports.daily"},
        "task_sent_event",
    ),
    (
        "queue Kanchi recorded when it sent the task",
        [event("orig"), event("rerun", "task-received"), *kanchi_rerun("orig", "rerun", "bulk")],
        "rerun",
        {"queue": "bulk"},
        "kanchi_rerun_record",
    ),
    (
        "queue of the original of a rerun",
        [
            event("orig", "task-sent", queue="critical"),
            event("rerun", "task-received"),
            TaskRerunRelationshipDB(original_task_id="orig", rerun_task_id="rerun"),
        ],
        "rerun",
        {"queue": "critical"},
        "original_task",
    ),
    (
        "queue of the original of a workflow retry",
        [
            event("orig", "task-sent", queue="critical"),
            event("retry", "task-received"),
            RetryRelationshipDB(task_id="retry", original_id="orig", retry_chain=[]),
        ],
        "retry",
        {"queue": "critical"},
        "original_task",
    ),
    (
        "unknown: only task-received and later events",
        [event("t", "task-received"), event("t", offset=1)],
        "t",
        {},
        "unknown",
    ),
    (
        "unknown: the original's queue is unknown too",
        [
            event("orig"),
            event("rerun"),
            TaskRerunRelationshipDB(original_task_id="orig", rerun_task_id="rerun"),
        ],
        "rerun",
        {},
        "unknown",
    ),
]


class TestRouting(DatabaseTestCase):
    def test_routing_table(self):
        for situation, rows, task_id, options, source in ROUTING_CASES:
            with self.subTest(situation):
                self.setUp()
                self.session.add_all(rows)
                self.session.commit()
                dispatcher, send_task = fake_dispatcher()

                rerun_source = RerunSourceReader(self.session).read(task_id)
                dispatcher.send(
                    self.session,
                    rerun_source,
                    args=[1],
                    kwargs={},
                    kind=LineageKind.RERUN,
                )

                _, sent = send_task.call_args
                routing_options = {
                    key: sent[key] for key in ("queue", "exchange", "routing_key") if key in sent
                }
                self.assertEqual(routing_options, options)
                self.assertEqual(rerun_source.routing.source.value, source)
                self.assertNotEqual(sent.get("queue"), "default")
                self.tearDown()
        self.setUp()

    def test_unknown_queue_explains_itself(self):
        self.session.add(event("t", "task-received"))
        self.session.commit()

        routing = RerunSourceReader(self.session).read("t").routing

        self.assertIsNone(routing.queue)
        self.assertEqual(routing.note, UNKNOWN_QUEUE_NOTE)


# (situation, root_id, parent_id stored, expected root_id, expected parent_id)
IDENTITY_CASES = [
    ("task with a root keeps it", "root-1", "parent-1", "root-1", "parent-1"),
    ("task without a root becomes the root", None, None, "t", None),
]


@pytest.mark.parametrize(
    ("root_id", "parent_id", "expected_root", "expected_parent"),
    [case[1:] for case in IDENTITY_CASES],
    ids=[case[0] for case in IDENTITY_CASES],
)
def test_identity(root_id, parent_id, expected_root, expected_parent):
    case = DatabaseTestCase()
    case.setUp()
    try:
        case.session.add(event("t", root_id=root_id, parent_id=parent_id))
        case.session.add(action("action-9"))
        case.session.commit()
        dispatcher, send_task = fake_dispatcher()

        result = dispatcher.send(
            case.session,
            RerunSourceReader(case.session).read("t"),
            args=[1],
            kwargs={},
            kind=LineageKind.RERUN,
            action_id="action-9",
        )

        _, sent = send_task.call_args
        assert sent["root_id"] == expected_root
        assert sent["parent_id"] == expected_parent
        assert sent["task_id"] == result.task_id != "t"
        assert sent["headers"] == {
            "kanchi_rerun_of": "t",
            "kanchi_rerun_kind": "rerun",
            "kanchi_action_id": "action-9",
        }
    finally:
        case.tearDown()


class TestLineageAndPayload(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        self.session.add(event("t", queue="q"))
        self.session.add(action("a1"))
        self.session.commit()
        self.dispatcher, self.send_task = fake_dispatcher()
        self.source = RerunSourceReader(self.session).read("t")

    def test_rerun_is_recorded_as_a_rerun_of_the_action(self):
        result = self.dispatcher.send(
            self.session,
            self.source,
            args=[1],
            kwargs={},
            kind=LineageKind.RERUN,
            action_id="a1",
            created_by="ana",
        )

        rel = self.session.query(TaskRerunRelationshipDB).one()
        self.assertEqual(
            (rel.original_task_id, rel.rerun_task_id, rel.action_id, rel.created_by),
            ("t", result.task_id, "a1", "ana"),
        )
        self.assertEqual(self.session.query(RetryRelationshipDB).count(), 0)

    def test_retry_is_recorded_as_a_retry(self):
        result = self.dispatcher.send(
            self.session, self.source, args=[1], kwargs={}, kind=LineageKind.RETRY, countdown=5
        )

        self.assertEqual(TaskLineage(self.session).retry_depth(result.task_id), 1)
        self.assertEqual(self.session.query(TaskRerunRelationshipDB).count(), 0)
        _, sent = self.send_task.call_args
        self.assertEqual(sent["countdown"], 5)
        self.assertEqual(sent["headers"]["kanchi_rerun_kind"], "retry")
        self.assertNotIn("kanchi_action_id", sent["headers"])

    def test_typed_values_are_sent_as_python_objects(self):
        self.dispatcher.send(
            self.session,
            self.source,
            args=[{"__type__": "uuid", "__value__": "00000000-0000-0000-0000-000000000005"}],
            kwargs={"at": {"__type__": "datetime", "__value__": "2024-01-02T00:00:00+00:00"}},
            kind=LineageKind.RERUN,
        )

        _, sent = self.send_task.call_args
        self.assertEqual(sent["args"], [uuid.UUID(int=5)])
        self.assertEqual(sent["kwargs"], {"at": datetime(2024, 1, 2, tzinfo=UTC)})

    def test_a_marker_is_never_sent(self):
        marker = {"__kanchi_placeholder__": "celery_payload_truncated", "message": "x"}

        with self.assertRaises(PayloadError):
            self.dispatcher.send(
                self.session, self.source, args=[marker], kwargs={}, kind=LineageKind.RERUN
            )

        self.send_task.assert_not_called()
        self.assertEqual(self.session.query(TaskRerunRelationshipDB).count(), 0)

    def test_a_refused_send_records_no_lineage(self):
        self.send_task.side_effect = ConnectionError("broker down")

        with self.assertRaises(ConnectionError):
            self.dispatcher.send(
                self.session, self.source, args=[1], kwargs={}, kind=LineageKind.RERUN
            )

        self.assertEqual(self.session.query(TaskRerunRelationshipDB).count(), 0)

    def test_producer_is_created_once_on_first_use(self):
        calls = []

        def factory():
            calls.append(1)
            return self.dispatcher.producer

        lazy = TaskDispatcher(producer_factory=factory)
        self.assertTrue(lazy.available)
        self.assertEqual(calls, [])
        lazy.send(self.session, self.source, args=[1], kwargs={}, kind=LineageKind.RERUN)
        lazy.send(self.session, self.source, args=[1], kwargs={}, kind=LineageKind.RERUN)
        self.assertEqual(calls, [1])
        self.assertFalse(TaskDispatcher().available)


class TestLineageInterface(DatabaseTestCase):
    def test_resent_task_ids_covers_reruns_and_retries(self):
        lineage = TaskLineage(self.session)
        lineage.record(LineageLink("a", "a2", LineageKind.RERUN))
        lineage.record(LineageLink("b", "b2", LineageKind.RETRY))
        self.session.commit()

        self.assertEqual(lineage.resent_task_ids(["a", "b", "c", "a2"]), {"a", "b"})
        self.assertEqual(lineage.original_of("a2").kind, LineageKind.RERUN)
        self.assertEqual(lineage.original_of("b2").original_task_id, "b")
        self.assertIsNone(lineage.original_of("a"))
