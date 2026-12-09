"""The context a workflow sees for one event: condition fields and template variables.

Celery events carry different fields: only task-sent has the queue and routing key, only
task-sent and task-received have the name, arguments, root id and Celery's retry number,
and task-failed has none of them. ``build_event_context`` gives every task trigger the same
fields by filling what the event lacks from the task's earlier events in the database.
"""

from __future__ import annotations

import os
import re
from datetime import datetime
from typing import Any
from urllib.parse import quote

from constants import EventType, TaskState
from database import TaskEventDB, ensure_utc_isoformat
from models import TaskEvent, WorkerEvent

EVENT_STATE = {
    EventType.TASK_SENT.value: TaskState.PENDING.value,
    EventType.TASK_RECEIVED.value: TaskState.RECEIVED.value,
    EventType.TASK_STARTED.value: TaskState.RUNNING.value,
    EventType.TASK_SUCCEEDED.value: TaskState.SUCCESS.value,
    EventType.TASK_FAILED.value: TaskState.FAILED.value,
    EventType.TASK_RETRIED.value: TaskState.RETRY.value,
    EventType.TASK_REVOKED.value: TaskState.REVOKED.value,
    EventType.TASK_ORPHANED.value: TaskState.ORPHANED.value,
    EventType.WORKER_ONLINE.value: "ONLINE",
    EventType.WORKER_OFFLINE.value: "OFFLINE",
    EventType.WORKER_HEARTBEAT_MISSED.value: "OFFLINE",
}

# Fields copied from an event. Nested retry/rerun objects are left out: they repeat whole
# task events and are not useful to conditions or templates.
TASK_FIELDS = (
    "task_id",
    "task_name",
    "event_type",
    "hostname",
    "queue",
    "exchange",
    "routing_key",
    "root_id",
    "parent_id",
    "retries",
    "eta",
    "expires",
    "runtime",
    "exception",
    "traceback",
    "args",
    "kwargs",
    "result",
    "retry_count",
    "is_retry",
    "rerun_count",
    "is_rerun",
    "is_orphan",
)
WORKER_FIELDS = (
    "hostname",
    "event_type",
    "active",
    "processed",
    "loadavg",
    "freq",
    "sw_ident",
    "sw_ver",
    "sw_sys",
)

# Fields only task-sent and task-received carry; later events get them from those.
_INHERITED_FIELDS = ("root_id", "parent_id", "queue", "routing_key", "exchange", "retries")
_EXCEPTION_TYPE = re.compile(r"^\s*([A-Za-z_][\w.]*)\s*[(:]")


def exception_type(exception: Any) -> str | None:
    """``ValueError`` from Celery's ``ValueError('bad input')`` (or ``ValueError: ...``)."""
    if not exception or not isinstance(exception, str):
        return None
    match = _EXCEPTION_TYPE.match(exception)
    if match:
        return match.group(1).rsplit(".", 1)[-1]
    stripped = exception.strip()
    return stripped if stripped.isidentifier() else None


def _timestamp(value: Any) -> str | None:
    if isinstance(value, datetime):
        return ensure_utc_isoformat(value)
    return None if value is None else str(value)


def public_base_url() -> str | None:
    """The URL users open Kanchi at, without /ui: ``KANCHI_PUBLIC_URL``, else
    ``OAUTH_REDIRECT_BASE_URL``. None when neither is set."""
    base = (os.getenv("KANCHI_PUBLIC_URL") or os.getenv("OAUTH_REDIRECT_BASE_URL") or "").strip()
    return base.rstrip("/") or None


def ui_base_url() -> str | None:
    """Where the UI is, without a trailing slash: ``NUXT_PUBLIC_FRONTEND_URL`` when it is
    an absolute URL, else the public URL followed by that path (``/ui`` by default). None
    when neither says where Kanchi is reached."""
    frontend = (os.getenv("NUXT_PUBLIC_FRONTEND_URL") or "/ui").strip()
    if "://" in frontend:
        return frontend.rstrip("/")
    base = public_base_url()
    if not base:
        return None
    return f"{base}/{frontend.strip('/')}".rstrip("/")


def task_url(task_id: str | None) -> str | None:
    """A link to the task in the UI, when Kanchi knows where the UI is."""
    ui = ui_base_url()
    if not ui or not task_id:
        return None
    return f"{ui}/tasks/{quote(str(task_id), safe='')}"


def build_event_context(
    event: TaskEvent | WorkerEvent, trigger_type: str, session=None
) -> dict[str, Any]:
    """Return the flat dict that conditions, templates and actions read.

    With a session, task fields the event lacks are filled from the task's task-sent and
    task-received events, and ``task_url`` is set.
    """
    fields = TASK_FIELDS if isinstance(event, TaskEvent) else WORKER_FIELDS
    context: dict[str, Any] = {name: getattr(event, name, None) for name in fields}
    context["trigger_type"] = trigger_type
    context["timestamp"] = _timestamp(getattr(event, "timestamp", None))
    context["state"] = EVENT_STATE.get(event.event_type)
    # Celery has no separate worker name: the hostname (celery@host) names the worker.
    context["worker_name"] = context.get("hostname")

    if isinstance(event, TaskEvent):
        context["orphaned_at"] = _timestamp(event.orphaned_at)
        context["exception_type"] = exception_type(event.exception)
        if event.event_type == EventType.TASK_SENT.value:
            # task-sent comes from the process that sent the task, not from a worker.
            context["worker_name"] = None
        if session is not None:
            fill_from_earlier_events(context, session)
            context["task_url"] = task_url(event.task_id)
    return context


def _needs(context: dict[str, Any], name: str) -> bool:
    value = context.get(name)
    if name == "root_id":
        # Celery leaves root_id off later events and Kanchi then uses the task's own id.
        return not value or value == context.get("task_id")
    if name == "routing_key":
        return not value or value == "default"
    if name == "retries":
        return not value
    return value in (None, "")


def fill_from_earlier_events(context: dict[str, Any], session) -> None:
    """Fill root_id, parent_id, queue, routing_key, exchange and retries from earlier events."""
    task_id = context.get("task_id")
    missing = [name for name in _INHERITED_FIELDS if _needs(context, name)]
    if not task_id or not missing:
        return
    rows = (
        session.query(TaskEventDB)
        .filter(
            TaskEventDB.task_id == task_id,
            TaskEventDB.event_type.in_([EventType.TASK_SENT.value, EventType.TASK_RECEIVED.value]),
        )
        .order_by(TaskEventDB.timestamp.desc())
        .limit(4)
        .all()
    )
    for row in rows:
        for name in list(missing):
            value = getattr(row, name, None)
            if value in (None, "") or (name == "routing_key" and value == "default"):
                continue
            if name == "root_id" and value == task_id and row.event_type != "task-received":
                continue
            context[name] = value
            missing.remove(name)
