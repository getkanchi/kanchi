"""Does a queue need attention? The one reading of a queue's numbers.

The queue list and page, the navigation's count, the home page, workflows and metrics all
use this verdict (served with each queue as ``attention``), so they never disagree.

- ``bad``: messages wait and no worker consumes the queue (they will never drain).
- ``warn``: messages wait and the queue grew over the change window, the oldest message has
  waited longer than ``OLD_MESSAGE_SECONDS``, or the broker has no queue of this name.
- ``unknown``: Kanchi cannot read the depth (another broker, a standby process, an error);
  never counted as fine.
- ``ok``: messages wait and nothing above applies (a busy queue).
- ``quiet``: nothing waits.

``bad`` and ``warn`` need attention.
"""

from __future__ import annotations

from typing import Any

# A message that waited this long makes a queue worth a look.
OLD_MESSAGE_SECONDS = 300

LEVELS = ("bad", "warn", "unknown", "ok", "quiet")
NEEDS_ATTENTION = frozenset({"bad", "warn"})

# The rule in one sentence, for a title or a note.
RULE = (
    "A queue needs attention when messages wait in it and no worker consumes it, when its "
    "backlog is growing, when its oldest message has waited over five minutes, or when the "
    "broker has no queue of that name."
)


def _count(value: int) -> str:
    return f"{value:,}"


def _plural(count: int, one: str, many: str | None = None) -> str:
    return f"{_count(count)} {one if count == 1 else (many or one + 's')}"


def format_seconds(value: float) -> str:
    """``0s``, ``<1s``, ``42s``, ``12m 05s``, ``3h 04m``, ``2d 03h`` (as the browser writes)."""
    seconds = max(0.0, value)
    if seconds == 0:
        return "0s"
    if seconds < 1:
        return "<1s"
    whole = int(seconds)
    if whole < 60:
        return f"{whole}s"

    def two(major: int, major_unit: str, minor: int, minor_unit: str) -> str:
        return f"{major}{major_unit} {minor:02d}{minor_unit}" if minor else f"{major}{major_unit}"

    if whole < 3600:
        return two(whole // 60, "m", whole % 60, "s")
    if whole < 86400:
        return two(whole // 3600, "h", (whole % 3600) // 60, "m")
    return two(whole // 86400, "d", (whole % 86400) // 3600, "h")


def _change(value: int) -> str:
    if value == 0:
        return "0"
    return f"+{_count(value)}" if value > 0 else f"−{_count(-value)}"


def broker_unknown_reason(broker: Any) -> str | None:
    """Why depth is unknown for every queue (from the broker status), or None when read.

    ``broker`` has ``role``, ``available`` and ``reason`` (attributes or keys)."""
    if broker is None:
        return None

    def get(name):
        return broker.get(name) if isinstance(broker, dict) else getattr(broker, name, None)

    role, reason = get("role"), get("reason")
    if role == "standby":
        return reason or (
            "Another Kanchi process reads the broker; this one does not know queue depth."
        )
    if role == "stopped":
        return reason or "The queue monitor is not running in this process."
    if not get("available"):
        return reason or "Kanchi cannot read queue depth from this broker."
    return None


def assess(queue: dict[str, Any], broker: Any = None) -> dict[str, Any]:
    """The verdict on one queue summary: level, label (one or two words), detail (why) and
    needs_attention."""
    level, label, detail = _assess(queue, broker)
    return {
        "level": level,
        "label": label,
        "detail": detail,
        "needs_attention": level in NEEDS_ATTENTION,
    }


def _assess(queue: dict[str, Any], broker: Any) -> tuple[str, str, str]:
    if queue.get("error"):
        return "unknown", "Unknown", str(queue["error"])
    if queue.get("exists") is False:
        return (
            "warn",
            "Not on broker",
            "The broker has no queue of this name: tasks sent to it are lost or routed elsewhere.",
        )
    depth = queue.get("depth")
    if depth is None:
        reason = broker_unknown_reason(broker)
        return "unknown", "Unknown", reason or "Kanchi has not read this queue's depth yet."
    if depth == 0:
        return "quiet", "Empty", "Nothing waits in this queue."
    waiting = f"{_plural(depth, 'message')} waiting"
    consumers = queue.get("consumers")
    if consumers == 0:
        return (
            "bad",
            "No consumers",
            f"{waiting} and no worker consumes this queue, so nothing will drain it.",
        )
    growth = queue.get("depth_change") or 0
    if growth > 0:
        window = queue.get("change_window_seconds")
        when = f"in {format_seconds(window)}" if window else "recently"
        return (
            "warn",
            "Growing",
            f"{waiting}, {_change(growth)} {when}: messages arrive faster than workers take them.",
        )
    oldest = queue.get("oldest_age_seconds")
    if isinstance(oldest, int | float) and oldest > OLD_MESSAGE_SECONDS:
        return "warn", "Old messages", f"{waiting}; the oldest has waited {format_seconds(oldest)}."
    label = "Draining" if growth < 0 else "Waiting"
    if consumers is None:
        return "ok", label, f"{waiting}; Kanchi does not know how many workers consume it."
    return "ok", label, f"{waiting}, {_plural(consumers, 'consumer')}."
