"""services/queue_health.py: whether a queue needs attention, and why, in the UI's words."""

import pytest

from services.queue_health import assess, format_seconds

BASE = {
    "depth": 0,
    "consumers": 1,
    "depth_change": 0,
    "oldest_age_seconds": None,
    "exists": None,
    "error": None,
    "change_window_seconds": 300,
}
LEADER = {"role": "leader", "available": True, "reason": None}


@pytest.mark.parametrize(
    ("fields", "level", "label", "detail"),
    [
        ({}, "quiet", "Empty", "Nothing waits in this queue."),
        (
            {"depth": 5, "consumers": 0},
            "bad",
            "No consumers",
            "5 messages waiting and no worker consumes this queue, so nothing will drain it.",
        ),
        (
            {"depth": 1234, "depth_change": 3},
            "warn",
            "Growing",
            "1,234 messages waiting, +3 in 5m: messages arrive faster than workers take them.",
        ),
        (
            {"depth": 5, "oldest_age_seconds": 905},
            "warn",
            "Old messages",
            "5 messages waiting; the oldest has waited 15m 05s.",
        ),
        ({"depth": 5, "depth_change": -2}, "ok", "Draining", "5 messages waiting, 1 consumer."),
        (
            {"depth": 1, "consumers": None},
            "ok",
            "Waiting",
            "1 message waiting; Kanchi does not know how many workers consume it.",
        ),
        ({"exists": False}, "warn", "Not on broker", None),
        ({"depth": 3, "error": "timeout"}, "unknown", "Unknown", "timeout"),
        ({"depth": None}, "unknown", "Unknown", "Kanchi has not read this queue's depth yet."),
    ],
)
def test_the_verdict(fields, level, label, detail):
    verdict = assess({**BASE, **fields}, LEADER)
    assert (verdict["level"], verdict["label"]) == (level, label)
    if detail is not None:
        assert verdict["detail"] == detail
    assert verdict["needs_attention"] is (level in ("bad", "warn"))


def test_unknown_is_never_fine_and_says_why():
    standby = {"role": "standby", "available": False, "reason": "Another process polls."}
    assert assess({**BASE, "depth": None}, standby) == {
        "level": "unknown",
        "label": "Unknown",
        "detail": "Another process polls.",
        "needs_attention": False,
    }


@pytest.mark.parametrize(
    ("seconds", "text"),
    [
        (0, "0s"),
        (0.4, "<1s"),
        (42, "42s"),
        (120, "2m"),
        (725, "12m 05s"),
        (3840, "1h 04m"),
        (183600, "2d 03h"),
    ],
)
def test_durations_read_as_in_the_browser(seconds, text):
    assert format_seconds(seconds) == text
