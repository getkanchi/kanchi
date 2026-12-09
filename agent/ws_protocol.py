"""WebSocket protocol version 2: messages and the environment matcher.

docs/websocket-protocol.md is the specification; this module and connection_manager.py
implement it. Version 1 (no hello) is unchanged and needs nothing from here except the
resync message.

The environment matcher is a port of the browser's matcher
(frontend/app/composables/useEnvironmentMatcher.ts), not of the SQL filter in
services/utils.py or of EnvironmentService.matches_patterns: the browser decided what a live
event belongs to until now, and server and browser must agree on every event. The SQL filter
and fnmatch differ from it in case handling, in "?" and "_" and in AND/OR semantics (see the
report that came with this module); tests/unit/test_ws_environment_matcher.py checks the port
against the browser code itself.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any

PROTOCOL_V1 = 1
PROTOCOL_V2 = 2
LATEST_PROTOCOL = PROTOCOL_V2
SUPPORTED_PROTOCOLS = (PROTOCOL_V1, PROTOCOL_V2)

# Limits on what a client may send as its environment.
MAX_PATTERNS = 200
MAX_PATTERN_LENGTH = 1000

RESYNC_CLIENT_QUEUE_FULL = "client_queue_full"
RESYNC_SERVER_BACKLOG = "server_backlog"


def _now() -> str:
    return datetime.now(UTC).isoformat()


def dumps(message: dict[str, Any]) -> str:
    return json.dumps(message, separators=(",", ":"))


def resync_message(reason: str) -> str:
    return dumps({"type": "resync", "reason": reason, "timestamp": _now()})


def heartbeat_message() -> str:
    return dumps({"type": "heartbeat", "timestamp": _now()})


def pong_message() -> str:
    return dumps({"type": "pong", "timestamp": _now()})


def error_message(error: str, detail: str, **extra: Any) -> str:
    return dumps({"type": "error", "error": error, "detail": detail, **extra})


def hello_ok_message(
    protocol: int,
    environment: EnvironmentMatcher | None,
    batch_interval: float,
    heartbeat_interval: float,
) -> str:
    return dumps(
        {
            "type": "hello_ok",
            "protocol": protocol,
            "environment": environment.as_dict() if environment else None,
            "batch_interval_ms": round(batch_interval * 1000),
            "heartbeat_interval_ms": round(heartbeat_interval * 1000),
        }
    )


def environment_set_message(environment: EnvironmentMatcher | None) -> str:
    return dumps(
        {"type": "environment_set", "environment": environment.as_dict() if environment else None}
    )


def batch_frame(messages: Iterable[str]) -> str:
    """One version 2 frame; the messages are already JSON text and are not re-encoded."""
    return '{"type":"batch","messages":[' + ",".join(messages) + "]}"


def negotiate(requested: Any) -> int | None:
    """The protocol to speak for a hello's "protocol" value, or None if it cannot be served."""
    if isinstance(requested, bool) or not isinstance(requested, int):
        return None
    if requested < PROTOCOL_V2:
        return None
    return min(requested, LATEST_PROTOCOL)


class InvalidEnvironment(ValueError):
    pass


# --- The browser's matcher, ported -----------------------------------------------------------
#
# useEnvironmentMatcher.ts builds, per pattern, new RegExp(`^${escaped}$`, 'i') where "*" became
# ".*", "?" became "." and every other character is literal, after pattern.trim(); the value is
# trimmed too. JavaScript strings are UTF-16 code units, "." matches one unit other than a line
# terminator, and the "i" flag (without "u") compares units after Canonicalize(), which upper-
# cases a unit unless that gives more than one unit or turns a non-ASCII unit into ASCII. The
# code below does exactly that on UTF-16 code units, with a linear-time wildcard match instead
# of a backtracking regular expression (patterns come from clients).

_STAR = -1
_ANY = -2
_LINE_TERMINATORS = frozenset((0x0A, 0x0D, 0x2028, 0x2029))
# String.prototype.trim(): WhiteSpace (TAB, VT, FF, ZWNBSP and every Zs character) and
# LineTerminator. Python's str.strip() uses a different set.
_JS_WHITESPACE = "".join(
    chr(c)
    for c in (
        0x09,
        0x0A,
        0x0B,
        0x0C,
        0x0D,
        0x20,
        0xA0,
        0x1680,
        *range(0x2000, 0x200B),
        0x2028,
        0x2029,
        0x202F,
        0x205F,
        0x3000,
        0xFEFF,
    )
)


def _js_trim(value: str) -> str:
    return value.strip(_JS_WHITESPACE)


@lru_cache(maxsize=4096)
def _canonicalize(unit: int) -> int:
    if unit < 128:
        return unit - 32 if 97 <= unit <= 122 else unit
    if 0xD800 <= unit <= 0xDFFF:
        return unit
    upper = chr(unit).upper()
    if len(upper) != 1:
        return unit
    upper_unit = ord(upper)
    if upper_unit > 0xFFFF or upper_unit < 128:
        return unit
    return upper_unit


def _units(value: str) -> list[int]:
    data = value.encode("utf-16-le", "surrogatepass")
    return [_canonicalize(data[i] | (data[i + 1] << 8)) for i in range(0, len(data), 2)]


def _compile(pattern: str) -> tuple[int, ...]:
    tokens: list[int] = []
    for unit in _units(_js_trim(pattern)):
        if unit == 0x2A:  # *
            if not tokens or tokens[-1] != _STAR:
                tokens.append(_STAR)
        elif unit == 0x3F:  # ?
            tokens.append(_ANY)
        else:
            tokens.append(unit)
    return tuple(tokens)


def _wildcard_match(pattern: tuple[int, ...], value: list[int]) -> bool:
    """Anchored match; wildcards match any unit (the value has no line terminators)."""
    p = v = 0
    star = -1
    mark = 0
    while v < len(value):
        if p < len(pattern) and (pattern[p] == _ANY or pattern[p] == value[v]):
            p += 1
            v += 1
        elif p < len(pattern) and pattern[p] == _STAR:
            star = p
            mark = v
            p += 1
        elif star != -1:
            p = star + 1
            mark += 1
            v = mark
        else:
            return False
    while p < len(pattern) and pattern[p] == _STAR:
        p += 1
    return p == len(pattern)


def _match_with_line_terminators(pattern: tuple[int, ...], value: list[int]) -> bool:
    """The rare value with a line break inside: "." and ".*" must not cross it, as in JS."""
    import re

    not_terminator = "[^\n\r  ]"
    parts = []
    for token in pattern:
        if token == _STAR:
            parts.append(not_terminator + "*")
        elif token == _ANY:
            parts.append(not_terminator)
        else:
            parts.append(re.escape(chr(token)))
    return re.fullmatch("".join(parts), "".join(chr(u) for u in value)) is not None


def _pattern_matches(pattern: tuple[int, ...], value: list[int]) -> bool:
    if any(unit in _LINE_TERMINATORS for unit in value):
        return _match_with_line_terminators(pattern, value)
    return _wildcard_match(pattern, value)


class EnvironmentMatcher:
    """matchesEnvironment() of the browser for one environment, with results memoised.

    Create instances with EnvironmentMatcher.of(); equal environments share one instance, so
    the fan-out evaluates an event once per distinct environment, not once per client.
    """

    _MEMO_LIMIT = 4096

    def __init__(self, queue_patterns: tuple[str, ...], worker_patterns: tuple[str, ...]):
        self.queue_patterns = queue_patterns
        self.worker_patterns = worker_patterns
        self._queue = [_compile(p) for p in queue_patterns]
        self._worker = [_compile(p) for p in worker_patterns]
        self._memo: dict[tuple[str | None, str | None], bool] = {}

    @staticmethod
    @lru_cache(maxsize=256)
    def of(queue_patterns: tuple[str, ...], worker_patterns: tuple[str, ...]) -> EnvironmentMatcher:
        return EnvironmentMatcher(queue_patterns, worker_patterns)

    @classmethod
    def from_message(cls, environment: Any) -> EnvironmentMatcher | None:
        """Parse the "environment" member of hello or set_environment. None means everything.

        Accepts the environment object the REST API returns (other members are ignored).
        Raises InvalidEnvironment.
        """
        if environment is None:
            return None
        if not isinstance(environment, dict):
            raise InvalidEnvironment("environment must be an object or null")
        lists = []
        for name in ("queue_patterns", "worker_patterns"):
            patterns = environment.get(name)
            if patterns is None:
                patterns = []
            if not isinstance(patterns, list) or not all(isinstance(p, str) for p in patterns):
                raise InvalidEnvironment(f"{name} must be a list of strings")
            if len(patterns) > MAX_PATTERNS:
                raise InvalidEnvironment(f"{name} has more than {MAX_PATTERNS} patterns")
            if any(len(p) > MAX_PATTERN_LENGTH for p in patterns):
                raise InvalidEnvironment(
                    f"a pattern in {name} is longer than {MAX_PATTERN_LENGTH} characters"
                )
            lists.append(tuple(patterns))
        return cls.of(lists[0], lists[1])

    def as_dict(self) -> dict[str, list[str]]:
        return {
            "queue_patterns": list(self.queue_patterns),
            "worker_patterns": list(self.worker_patterns),
        }

    @staticmethod
    def _any(value: str | None, compiled: list[tuple[int, ...]]) -> bool:
        if not value or not compiled:
            return False
        normalized = _js_trim(value)
        if not normalized:
            return False
        units = _units(normalized)
        return any(_pattern_matches(pattern, units) for pattern in compiled)

    def matches(self, queue_value: str | None, worker_value: str | None) -> bool:
        """matchesEnvironment({routing_key ?? queue, hostname}, environment)."""
        key = (queue_value, worker_value)
        cached = self._memo.get(key)
        if cached is not None:
            return cached
        has_queue = bool(self._queue)
        has_worker = bool(self._worker)
        if not has_queue and not has_worker:
            result = True
        else:
            queue_ok = has_queue and self._any(queue_value, self._queue)
            worker_ok = has_worker and self._any(worker_value, self._worker)
            if has_queue and has_worker:
                result = queue_ok or worker_ok
            else:
                result = queue_ok if has_queue else worker_ok
        if len(self._memo) >= self._MEMO_LIMIT:
            self._memo.clear()
        self._memo[key] = result
        return result


def matches_environment(target: dict[str, Any], environment: EnvironmentMatcher | None) -> bool:
    """The browser's function signature, for tests: target has hostname, routing_key, queue."""
    if environment is None:
        return True
    routing_key = target.get("routing_key")
    queue_value = routing_key if routing_key is not None else target.get("queue")
    return environment.matches(queue_value, target.get("hostname"))
