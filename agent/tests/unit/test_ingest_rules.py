"""Which clock an event is placed by, and which event decides a task's state."""

from datetime import UTC, datetime, timedelta

import pytest

from ingest_rules import (
    CLOCK_AHEAD,
    CLOCK_BEHIND,
    CLOCK_MISSING,
    dedupe_key,
    event_time,
    supersedes,
)

T = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
LATER = T + timedelta(seconds=5)


@pytest.mark.parametrize(
    ("new", "old", "expected"),
    [
        # A result is never replaced by an event that logically happened before it.
        ("task-started", "task-succeeded", False),
        ("task-received", "task-failed", False),
        ("task-sent", "task-started", False),
        ("task-started", "task-revoked", False),
        # Progress moves forward.
        ("task-received", "task-sent", True),
        ("task-started", "task-received", True),
        ("task-succeeded", "task-started", True),
        ("task-failed", "task-received", True),
        ("task-revoked", "task-received", True),
        # Success outranks failure, as in Celery.
        ("task-failed", "task-succeeded", False),
        ("task-succeeded", "task-failed", True),
    ],
)
def test_precedence_decides_whatever_the_arrival_order(new, old, expected):
    # Even an event stamped later cannot undo a state that logically comes after it.
    assert supersedes(new, LATER, old, T) is expected


def test_equal_states_are_decided_by_time():
    assert supersedes("task-started", LATER, "task-started", T)
    assert not supersedes("task-started", T, "task-started", LATER)
    assert supersedes("task-started", T, "task-started", T)  # a tie goes to the later arrival


def test_retries_are_decided_by_time():
    # A Celery retry reuses the task id: RETRY, then RECEIVED and STARTED again.
    assert supersedes("task-received", LATER, "task-retried", T)
    assert supersedes("task-retried", LATER, "task-started", T)
    # A task-retried that arrives after the final success does not undo it.
    assert not supersedes("task-retried", T, "task-succeeded", LATER)


def test_nothing_stored_means_the_event_wins():
    assert supersedes("task-sent", T, None, None)


def test_event_time_uses_the_senders_clock():
    received = T.timestamp() + 3
    when, fallback = event_time({"timestamp": T.timestamp()}, received, 300, 86400)
    assert (when, fallback) == (T, None)


def test_event_time_ignores_the_senders_utc_offset():
    # The timestamp is an epoch; a worker in UTC+2 sends utcoffset -2 with the same epoch.
    event = {"timestamp": T.timestamp(), "utcoffset": -2}
    assert event_time(event, T.timestamp(), 300, 86400) == (T, None)


@pytest.mark.parametrize(
    ("stamp", "reason"),
    [
        (None, CLOCK_MISSING),
        ("yesterday", CLOCK_MISSING),
        (float("nan"), CLOCK_MISSING),
        (T.timestamp() + 3600, CLOCK_AHEAD),
        (T.timestamp() - 2 * 86400, CLOCK_BEHIND),
    ],
)
def test_an_unbelievable_clock_falls_back_to_the_receive_time(stamp, reason):
    when, fallback = event_time({"timestamp": stamp}, T.timestamp(), 300, 86400)
    assert (when, fallback) == (T, reason)


def test_a_backlog_keeps_the_events_own_time():
    # Waited an hour on the broker: still placed when it happened.
    stamp = T.timestamp() - 3600
    assert event_time({"timestamp": stamp}, T.timestamp(), 300, 86400)[0] == T - timedelta(hours=1)


def test_dedupe_key():
    event = {"uuid": "t1", "type": "task-started", "timestamp": 1.5, "hostname": "w1"}
    assert dedupe_key(event) == ("t1", "task-started", 1.5, "w1")
    assert dedupe_key({**event, "timestamp": None}) is None
    assert dedupe_key({**event, "uuid": ""}) is None
