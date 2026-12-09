"""Shared workflow metadata: triggers, and the condition fields each trigger provides."""

from typing import Any

TRIGGER_METADATA = [
    {
        "type": "task.sent",
        "label": "Task Sent",
        "description": "Task dispatched to the broker",
        "category": "task",
    },
    {
        "type": "task.received",
        "label": "Task Received",
        "description": "Worker received the task",
        "category": "task",
    },
    {
        "type": "task.started",
        "label": "Task Started",
        "description": "Task execution began",
        "category": "task",
    },
    {
        "type": "task.succeeded",
        "label": "Task Succeeded",
        "description": "Task finished successfully",
        "category": "task",
    },
    {
        "type": "task.failed",
        "label": "Task Failed",
        "description": "Task raised an exception",
        "category": "task",
    },
    {
        "type": "task.retried",
        "label": "Task Retried",
        "description": "Celery retried the task",
        "category": "task",
    },
    {
        "type": "task.revoked",
        "label": "Task Revoked",
        "description": "Task was revoked or cancelled",
        "category": "task",
    },
    {
        "type": "task.orphaned",
        "label": "Task Orphaned",
        "description": "Worker disappeared while processing the task",
        "category": "task",
    },
    {
        "type": "worker.online",
        "label": "Worker Online",
        "description": "Worker joined the cluster",
        "category": "worker",
    },
    {
        "type": "worker.offline",
        "label": "Worker Offline",
        "description": "Worker left the cluster",
        "category": "worker",
    },
    {
        "type": "worker.heartbeat",
        "label": "Worker Heartbeat Missed",
        "description": "No heartbeat from a worker within the timeout (30 s)",
        "category": "worker",
    },
]

EVENT_TRIGGER_MAP = {
    "task-sent": "task.sent",
    "task-received": "task.received",
    "task-started": "task.started",
    "task-succeeded": "task.succeeded",
    "task-failed": "task.failed",
    "task-retried": "task.retried",
    "task-revoked": "task.revoked",
    "task-orphaned": "task.orphaned",
    "worker-online": "worker.online",
    "worker-offline": "worker.offline",
    # The trigger type keeps its historical id so stored workflows stay valid. It fires
    # when the health monitor finds a worker silent, never on a received heartbeat.
    "worker-heartbeat-missed": "worker.heartbeat",
}

TASK_TRIGGERS = [
    "task.sent",
    "task.received",
    "task.started",
    "task.succeeded",
    "task.failed",
    "task.retried",
    "task.revoked",
    "task.orphaned",
]
WORKER_TRIGGERS = ["worker.online", "worker.offline", "worker.heartbeat"]
ALL_TRIGGERS = TASK_TRIGGERS + WORKER_TRIGGERS

_QUEUE_NOTE = (
    "Only task-sent events carry it: set task_send_sent_event = True on the Celery app "
    "that sends tasks, or this field is empty."
)

# Fields the condition builder offers, and the triggers whose events provide them. The
# context is built by services/workflow_context.py; tests check that each listed field is
# filled for each listed trigger.
CONDITION_FIELDS: list[dict[str, Any]] = [
    {"field": "task_name", "label": "Task name", "type": "string", "triggers": TASK_TRIGGERS},
    {"field": "task_id", "label": "Task ID", "type": "string", "triggers": TASK_TRIGGERS},
    {
        "field": "root_id",
        "label": "Root ID (task chain)",
        "type": "string",
        "triggers": TASK_TRIGGERS,
    },
    {"field": "parent_id", "label": "Parent ID", "type": "string", "triggers": TASK_TRIGGERS},
    {
        "field": "queue",
        "label": "Queue",
        "type": "string",
        "triggers": TASK_TRIGGERS,
        "note": _QUEUE_NOTE,
    },
    {
        "field": "routing_key",
        "label": "Routing key",
        "type": "string",
        "triggers": TASK_TRIGGERS,
        "note": _QUEUE_NOTE,
    },
    {
        "field": "hostname",
        "label": "Worker",
        "type": "string",
        # task-sent comes from the sending process, so it has no worker.
        "triggers": [t for t in TASK_TRIGGERS if t != "task.sent"] + WORKER_TRIGGERS,
    },
    {
        "field": "retries",
        "label": "Celery retry number",
        "type": "number",
        "triggers": TASK_TRIGGERS,
    },
    {
        "field": "retry_count",
        "label": "Kanchi retries in chain",
        "type": "number",
        "triggers": [t for t in TASK_TRIGGERS if t != "task.orphaned"],
    },
    {
        "field": "exception_type",
        "label": "Exception type",
        "type": "string",
        "triggers": ["task.failed", "task.retried"],
    },
    {
        "field": "exception",
        "label": "Exception message",
        "type": "string",
        "triggers": ["task.failed", "task.retried"],
    },
    {
        "field": "runtime",
        "label": "Runtime (seconds)",
        "type": "number",
        "triggers": ["task.succeeded"],
    },
]

# Accepted in stored workflows and filled in the context, but not offered: on a workflow
# with one trigger they are constant (state, event_type) or repeat another field
# (worker_name is the hostname).
HIDDEN_CONDITION_FIELDS: list[dict[str, Any]] = [
    {"field": "state", "label": "State", "type": "string", "triggers": ALL_TRIGGERS},
    {"field": "event_type", "label": "Event type", "type": "string", "triggers": ALL_TRIGGERS},
    {
        "field": "worker_name",
        "label": "Worker name",
        "type": "string",
        "triggers": [t for t in ALL_TRIGGERS if t != "task.sent"],
    },
]


def condition_fields_for(trigger_type: str) -> list[dict[str, Any]]:
    """The fields the builder offers for a trigger."""
    return [field for field in CONDITION_FIELDS if trigger_type in field["triggers"]]


def condition_field_for(trigger_type: str, name: str) -> dict[str, Any] | None:
    """The field definition if a condition on ``name`` can work for this trigger."""
    for field in CONDITION_FIELDS + HIDDEN_CONDITION_FIELDS:
        if field["field"] == name and trigger_type in field["triggers"]:
            return field
    return None
