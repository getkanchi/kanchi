"""Each condition field the builder offers is filled for every trigger it is offered on.

Events are built the way the monitor builds them from real Celery event dicts, so a field
that only task-sent carries (queue) must come from the stored task-sent event.
"""

from datetime import UTC, datetime

import pytest

from models import TaskEvent, WorkerEvent
from services.task_service import TaskService
from services.workflow_catalog import (
    CONDITION_FIELDS,
    EVENT_TRIGGER_MAP,
    HIDDEN_CONDITION_FIELDS,
    TASK_TRIGGERS,
    WORKER_TRIGGERS,
)
from services.workflow_context import build_event_context, exception_type, task_url
from tests.base import DatabaseTestCase

TASK_ID = "6b1c3a50-0000-4000-8000-000000000001"
ROOT_ID = "6b1c3a50-0000-4000-8000-0000000000aa"
PARENT_ID = "6b1c3a50-0000-4000-8000-0000000000bb"

SENT = {
    "type": "task-sent",
    "uuid": TASK_ID,
    "name": "tasks.pay",
    "args": "(1,)",
    "kwargs": "{}",
    "retries": 2,
    "eta": None,
    "expires": None,
    "queue": "billing",
    "exchange": "",
    "routing_key": "billing",
    "root_id": ROOT_ID,
    "parent_id": PARENT_ID,
    "hostname": "gen@web-1",
}
RECEIVED = {
    "type": "task-received",
    "uuid": TASK_ID,
    "name": "tasks.pay",
    "args": "(1,)",
    "kwargs": "{}",
    "root_id": ROOT_ID,
    "parent_id": PARENT_ID,
    "retries": 2,
    "hostname": "celery@worker-1",
}
LATER = {
    "task-started": {"hostname": "celery@worker-1", "pid": 1},
    "task-succeeded": {"hostname": "celery@worker-1", "result": "'ok'", "runtime": 1.25},
    "task-failed": {
        "hostname": "celery@worker-1",
        "exception": "ValueError('card declined')",
        "traceback": "Traceback ...",
    },
    "task-retried": {
        "hostname": "celery@worker-1",
        "exception": "Retry('in 5s')",
        "traceback": "Traceback ...",
    },
    "task-revoked": {
        "hostname": "celery@worker-1",
        "terminated": True,
        "signum": 15,
        "expired": False,
    },
}
TRIGGER_EVENT = {trigger: event for event, trigger in EVENT_TRIGGER_MAP.items()}


class TestContextPerTrigger(DatabaseTestCase):
    def store(self, celery_event):
        event = TaskEvent.from_celery_event(celery_event, "tasks.pay")
        TaskService(self.session).save_task_event(event)
        return event

    def event_for(self, trigger):
        event_type = TRIGGER_EVENT[trigger]
        if trigger == "task.sent":
            return TaskEvent.from_celery_event(SENT, "tasks.pay")
        if trigger == "task.received":
            return TaskEvent.from_celery_event(RECEIVED, "tasks.pay")
        if trigger == "task.orphaned":
            # As OrphanDetectionService.create_orphan_events builds it.
            return TaskEvent(
                task_id=TASK_ID,
                task_name="tasks.pay",
                event_type="task-orphaned",
                hostname="celery@worker-1",
                timestamp=datetime.now(UTC),
                routing_key="default",
                is_orphan=True,
                orphaned_at=datetime.now(UTC),
            )
        if trigger in WORKER_TRIGGERS:
            return WorkerEvent(
                hostname="celery@worker-1", event_type=event_type, timestamp=datetime.now(UTC)
            )
        celery_event = {"type": event_type, "uuid": TASK_ID, **LATER[event_type]}
        return TaskEvent.from_celery_event(celery_event, "tasks.pay")

    def test_every_offered_field_is_filled(self):
        self.store(SENT)
        self.store(RECEIVED)
        for trigger in TASK_TRIGGERS + WORKER_TRIGGERS:
            context = build_event_context(self.event_for(trigger), trigger, self.session)
            for field in CONDITION_FIELDS + HIDDEN_CONDITION_FIELDS:
                if trigger in field["triggers"]:
                    assert context.get(field["field"]) is not None, (trigger, field["field"])

    def test_values_come_from_the_right_events(self):
        self.store(SENT)
        self.store(RECEIVED)
        context = build_event_context(self.event_for("task.failed"), "task.failed", self.session)
        assert context["queue"] == "billing"
        assert context["routing_key"] == "billing"
        assert context["root_id"] == ROOT_ID
        assert context["parent_id"] == PARENT_ID
        assert context["retries"] == 2
        assert context["hostname"] == context["worker_name"] == "celery@worker-1"
        assert context["state"] == "FAILED"
        assert context["exception_type"] == "ValueError"
        assert "retry_of" not in context

    def test_task_sent_has_no_worker(self):
        context = build_event_context(self.event_for("task.sent"), "task.sent", self.session)
        assert context["worker_name"] is None

    def test_without_earlier_events_fields_stay_empty_rather_than_wrong(self):
        context = build_event_context(self.event_for("task.failed"), "task.failed", self.session)
        assert context["queue"] is None
        assert context["root_id"] == TASK_ID  # Celery's default when it sends none


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("ValueError('bad')", "ValueError"),
        ("requests.exceptions.ConnectionError('x')", "ConnectionError"),
        ("KeyError: 'k'", "KeyError"),
        ("SoftTimeLimitExceeded", "SoftTimeLimitExceeded"),
        ("something went wrong", None),
        (None, None),
    ],
)
def test_exception_type(text, expected):
    assert exception_type(text) == expected


def test_task_url_needs_a_public_url(monkeypatch):
    monkeypatch.delenv("NUXT_PUBLIC_FRONTEND_URL", raising=False)
    monkeypatch.delenv("KANCHI_PUBLIC_URL", raising=False)
    monkeypatch.delenv("OAUTH_REDIRECT_BASE_URL", raising=False)
    assert task_url("abc") is None
    monkeypatch.setenv("OAUTH_REDIRECT_BASE_URL", "https://kanchi.example.com/")
    assert task_url("abc") == "https://kanchi.example.com/ui/tasks/abc"
    monkeypatch.setenv("KANCHI_PUBLIC_URL", "https://ops.example.com/kanchi")
    assert task_url("a/b") == "https://ops.example.com/kanchi/ui/tasks/a%2Fb"


def test_an_absolute_frontend_url_is_the_ui(monkeypatch):
    monkeypatch.setenv("KANCHI_PUBLIC_URL", "https://ops.example.com/kanchi")
    monkeypatch.setenv("NUXT_PUBLIC_FRONTEND_URL", "https://ui.example.com/kanchi/ui/")
    assert task_url("t1") == "https://ui.example.com/kanchi/ui/tasks/t1"
    monkeypatch.setenv("NUXT_PUBLIC_FRONTEND_URL", "/console")
    assert task_url("t1") == "https://ops.example.com/kanchi/console/tasks/t1"
