"""Rules for ordering Celery task events: whose clock to trust and which state wins.

Kanchi used to stamp every event with the moment it received it, so after a backlog a
task's whole history collapsed into the moment the backlog drained, and whichever event
arrived last became the task's state. These rules use the time Celery put in the event
and Celery's own state precedence instead.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime
from typing import Any

from celery import states

from constants import EventType

# Celery's task state for each task event type (celery.events.state.TASK_EVENT_TO_STATE).
EVENT_STATE = {
    EventType.TASK_SENT.value: states.PENDING,
    EventType.TASK_RECEIVED.value: states.RECEIVED,
    EventType.TASK_STARTED.value: states.STARTED,
    EventType.TASK_SUCCEEDED.value: states.SUCCESS,
    EventType.TASK_FAILED.value: states.FAILURE,
    EventType.TASK_RETRIED.value: states.RETRY,
    EventType.TASK_REVOKED.value: states.REVOKED,
    "task-rejected": states.REJECTED,
}

# Why an event's own timestamp was not used.
CLOCK_MISSING = "missing"
CLOCK_AHEAD = "ahead"
CLOCK_BEHIND = "behind"


def event_time(
    event: dict[str, Any],
    received_at: float,
    max_ahead_seconds: float,
    max_behind_seconds: float,
) -> tuple[datetime, str | None]:
    """When the event happened, by the sender's clock, and why that clock was not used.

    ``event["timestamp"]`` is ``time.time()`` on the worker (or the producer, for
    task-sent): an absolute epoch, so the sender's time zone does not matter. The
    receiver is told not to "localize" it with the sender's ``utcoffset`` (Celery shifts
    the epoch by the difference between the two time zones, which is wrong for an
    epoch). A sender whose clock is more than ``max_ahead_seconds`` ahead of Kanchi's,
    or more than ``max_behind_seconds`` behind it, is not believed: the receive time is
    used and the reason returned, so it can be counted.
    """
    received = datetime.fromtimestamp(received_at, tz=UTC)
    stamp = event.get("timestamp")
    if isinstance(stamp, bool) or not isinstance(stamp, (int, float)) or not math.isfinite(stamp):
        return received, CLOCK_MISSING
    if stamp - received_at > max_ahead_seconds:
        return received, CLOCK_AHEAD
    if received_at - stamp > max_behind_seconds:
        return received, CLOCK_BEHIND
    return datetime.fromtimestamp(stamp, tz=UTC), None


def precedence(event_type: str | None) -> int:
    """Celery's precedence index for the event's state: lower wins (SUCCESS is 0)."""
    return int(states.precedence(EVENT_STATE.get(event_type or "")))


def supersedes(
    new_type: str,
    new_time: datetime,
    old_type: str | None,
    old_time: datetime | None,
) -> bool:
    """Whether an event of ``new_type`` replaces the stored state ``old_type``.

    Celery's own rule (``celery.events.state.Task.event``): an event whose state
    logically happens before the current one (task-started after task-succeeded,
    task-received after task-failed) does not replace it; it only fills in fields.
    Equal precedence is decided by time, later wins, and a tie by arrival.

    Retries are the exception, because a Celery retry reuses the task id and the same
    task goes from RETRY back to RECEIVED and STARTED. Celery lets any event replace
    RETRY and lets RETRY replace anything; here time decides whenever either side is a
    retry, so a task-retried that arrives after the task's final success cannot undo it.
    """
    if old_type is None or old_time is None:
        return True
    retried = EventType.TASK_RETRIED.value
    if new_type == retried or old_type == retried:
        return new_time >= old_time
    new_rank, old_rank = precedence(new_type), precedence(old_type)
    if new_rank != old_rank:
        return new_rank < old_rank
    return new_time >= old_time


def dedupe_key(event: dict[str, Any]) -> tuple | None:
    """What makes two deliveries the same task event; None when it cannot be told."""
    stamp = event.get("timestamp")
    task_id = event.get("uuid")
    if not task_id or isinstance(stamp, bool) or not isinstance(stamp, (int, float)):
        return None
    return (task_id, event.get("type"), float(stamp), event.get("hostname"))
