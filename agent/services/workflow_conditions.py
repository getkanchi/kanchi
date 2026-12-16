"""Workflow conditions: what each operator means, and the guard on user regular expressions.

Every condition compares one field of the event context (see services/workflow_context.py)
with the value the workflow author typed. The author types text in the builder, so the
stored value is often a string even when the field is a number; the operators below
compare by meaning rather than by Python type:

- ``equals`` / ``not_equals``: numbers compare as numbers when both sides are numbers
  (``3`` equals ``"3"`` and ``"3.0"``); booleans compare with ``true``/``false``/``1``/``0``;
  everything else compares as text, case-sensitively.
- ``in`` / ``not_in``: the value is a list, or text split on commas (spaces around each
  item are ignored). The field must equal one item, using the ``equals`` rules. It is never
  a substring test: ``queue in "high,low"`` does not match the queue ``hig``.
- ``contains`` / ``starts_with`` / ``ends_with``: text operations, case-sensitive.
- ``gt`` / ``gte`` / ``lt`` / ``lte``: numeric only. A side that is not a number makes the
  condition false.
- ``matches``: a regular expression searched in the field's text (``re.search``). Patterns
  are capped at 256 characters and the input at 4,096 characters, and a pattern is refused
  when it is saved if it could take exponential or very long time (see
  ``check_pattern_is_safe``).

A field the event does not provide (missing or null) never satisfies a positive operator;
``not_equals`` and ``not_in`` are then true, because the value is indeed not the one given.
"""

from __future__ import annotations

import logging
import math
import re
from typing import Any

from models import Condition, ConditionGroup, ConditionOperator

try:  # Python 3.11+: the parser moved to re._parser.
    from re import _constants as sre_constants  # type: ignore[attr-defined]
    from re import _parser as sre_parse  # type: ignore[attr-defined]
except ImportError:  # pragma: no cover - older interpreters
    import sre_constants  # type: ignore[no-redef]
    import sre_parse  # type: ignore[no-redef]

logger = logging.getLogger(__name__)

# Limits for the "matches" operator, whose regular expression comes from the workflow
# author and runs against task data on every matching event.
MAX_MATCH_PATTERN_LENGTH = 256
MAX_MATCH_INPUT_LENGTH = 4096
# More unbounded repeats than this in one pattern can still be slow on 4 KiB of input
# (each adjacent pair multiplies the work by the input length).
MAX_UNBOUNDED_REPEATS = 3

STRING_OPERATORS = [
    ConditionOperator.EQUALS,
    ConditionOperator.NOT_EQUALS,
    ConditionOperator.CONTAINS,
    ConditionOperator.STARTS_WITH,
    ConditionOperator.ENDS_WITH,
    ConditionOperator.MATCHES,
    ConditionOperator.IN,
    ConditionOperator.NOT_IN,
]
NUMBER_OPERATORS = [
    ConditionOperator.EQUALS,
    ConditionOperator.NOT_EQUALS,
    ConditionOperator.GREATER_THAN,
    ConditionOperator.GREATER_EQUAL,
    ConditionOperator.LESS_THAN,
    ConditionOperator.LESS_EQUAL,
    ConditionOperator.IN,
    ConditionOperator.NOT_IN,
]

_TRUE = {"true", "1", "yes"}
_FALSE = {"false", "0", "no"}

_REPEATS = {sre_constants.MAX_REPEAT, sre_constants.MIN_REPEAT}
if hasattr(sre_constants, "POSSESSIVE_REPEAT"):
    _REPEATS.add(sre_constants.POSSESSIVE_REPEAT)


# ==================== Regular expressions ====================


def _walk(items) -> list:
    """Flatten a parsed pattern into (op, av) pairs, descending into every subpattern."""
    found = []
    for op, av in items:
        found.append((op, av))
        if op in _REPEATS:
            found.extend(_walk(av[2]))
        elif op == sre_constants.SUBPATTERN:
            found.extend(_walk(av[-1]))
        elif op == sre_constants.BRANCH:
            for branch in av[1]:
                found.extend(_walk(branch))
        elif op in (sre_constants.ASSERT, sre_constants.ASSERT_NOT):
            found.extend(_walk(av[1]))
        elif op == getattr(sre_constants, "ATOMIC_GROUP", None):
            found.extend(_walk(av))
        elif op == sre_constants.GROUPREF_EXISTS:
            found.extend(_walk(av[1]))
            if av[2] is not None:
                found.extend(_walk(av[2]))
    return found


def _is_repeat_of_many(op, av) -> bool:
    return op in _REPEATS and av[1] > 1


def check_pattern_is_safe(pattern: str) -> None:
    """Raise ValueError for a pattern that can make ``re`` backtrack for a very long time.

    Python's ``re`` cannot be interrupted, and these patterns run on the workflow worker,
    so a slow one would stall every workflow. Refused:

    - a repeated group that contains another repeat, e.g. ``(a+)+`` or ``(\\w*\\s?)*``;
    - a repeated group that contains alternatives, e.g. ``(a|aa)+`` (use a character
      class such as ``[ab]+`` instead);
    - back-references such as ``(a)\\1``;
    - more than three unbounded repeats (``*``, ``+``, ``{n,}``) in one pattern.
    """
    try:
        parsed = sre_parse.parse(pattern)
    except re.error as exc:
        raise ValueError(f"Invalid regular expression {pattern!r}: {exc}") from exc

    nodes = _walk(list(parsed))
    unbounded = 0
    for op, av in nodes:
        if op in (sre_constants.GROUPREF, sre_constants.GROUPREF_EXISTS):
            raise ValueError("A 'matches' pattern may not use back-references")
        if not _is_repeat_of_many(op, av):
            continue
        if av[1] == sre_constants.MAXREPEAT:
            unbounded += 1
        inner = _walk(list(av[2]))
        if any(_is_repeat_of_many(iop, iav) for iop, iav in inner):
            raise ValueError(
                "A 'matches' pattern may not repeat a group that contains another repeat "
                "(such as (a+)+); it can take exponential time"
            )
        if any(iop == sre_constants.BRANCH for iop, _ in inner):
            raise ValueError(
                "A 'matches' pattern may not repeat a group of alternatives (such as "
                "(a|b)+); use a character class such as [ab]+"
            )
    if unbounded > MAX_UNBOUNDED_REPEATS:
        raise ValueError(
            f"A 'matches' pattern may use at most {MAX_UNBOUNDED_REPEATS} unbounded repeats "
            "(*, + or {n,})"
        )


def compile_match_pattern(pattern: Any, *, check_safety: bool = False) -> re.Pattern:
    """Compile a "matches" pattern, or raise ValueError if it is unusable or too long.

    ``check_safety`` also refuses patterns that can backtrack for a long time; saving a
    workflow uses it. Evaluation does not, so workflows saved before the check existed
    keep working (bounded by the length limits) instead of silently stopping.
    """
    if not isinstance(pattern, str):
        raise ValueError("A 'matches' condition needs a regular expression string")
    if len(pattern) > MAX_MATCH_PATTERN_LENGTH:
        raise ValueError(
            f"A 'matches' pattern may be at most {MAX_MATCH_PATTERN_LENGTH} characters"
        )
    if check_safety:
        check_pattern_is_safe(pattern)
    try:
        return re.compile(pattern)
    except re.error as exc:
        raise ValueError(f"Invalid regular expression {pattern!r}: {exc}") from exc


_PATTERN_CACHE: dict[str, re.Pattern] = {}
_PATTERN_CACHE_SIZE = 256


def _cached_pattern(pattern: Any) -> re.Pattern:
    if isinstance(pattern, str):
        cached = _PATTERN_CACHE.get(pattern)
        if cached is not None:
            return cached
    compiled = compile_match_pattern(pattern)
    if len(_PATTERN_CACHE) >= _PATTERN_CACHE_SIZE:
        _PATTERN_CACHE.clear()
    _PATTERN_CACHE[pattern] = compiled
    return compiled


# ==================== Value coercion ====================


def _as_number(value: Any) -> float | None:
    """A finite float for numbers and numeric text; None for anything else (and bools)."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        number = float(value)
    elif isinstance(value, str):
        try:
            number = float(value.strip())
        except ValueError:
            return None
    else:
        return None
    return number if math.isfinite(number) else None


def _as_text(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def values_equal(field_value: Any, expected: Any) -> bool:
    """Equality as the builder's user means it; see the module docstring."""
    if isinstance(field_value, bool) or isinstance(expected, bool):
        left = _as_bool(field_value)
        right = _as_bool(expected)
        return left is not None and left == right
    left_number = _as_number(field_value)
    right_number = _as_number(expected)
    if left_number is not None and right_number is not None:
        return left_number == right_number
    return _as_text(field_value) == _as_text(expected)


def _as_bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in _TRUE:
            return True
        if lowered in _FALSE:
            return False
    return None


def as_list(expected: Any) -> list[Any]:
    """The items of an ``in`` value: a list as is, text split on commas."""
    if isinstance(expected, (list, tuple, set)):
        return list(expected)
    if expected is None:
        return []
    if isinstance(expected, str):
        return [item.strip() for item in expected.split(",") if item.strip()]
    return [expected]


# ==================== Evaluation ====================


def evaluate_condition(condition: Condition, context: dict[str, Any]) -> bool:
    """Evaluate one condition against an event context. Never raises."""
    operator = condition.operator
    expected = condition.value
    field_value = context.get(condition.field)

    if field_value is None:
        return operator in (ConditionOperator.NOT_EQUALS, ConditionOperator.NOT_IN)

    try:
        if operator == ConditionOperator.EQUALS:
            return values_equal(field_value, expected)
        if operator == ConditionOperator.NOT_EQUALS:
            return not values_equal(field_value, expected)
        if operator == ConditionOperator.IN:
            return any(values_equal(field_value, item) for item in as_list(expected))
        if operator == ConditionOperator.NOT_IN:
            return not any(values_equal(field_value, item) for item in as_list(expected))
        if operator == ConditionOperator.CONTAINS:
            return _as_text(expected) in _as_text(field_value)
        if operator == ConditionOperator.STARTS_WITH:
            return _as_text(field_value).startswith(_as_text(expected))
        if operator == ConditionOperator.ENDS_WITH:
            return _as_text(field_value).endswith(_as_text(expected))
        if operator == ConditionOperator.MATCHES:
            pattern = _cached_pattern(expected)
            return bool(pattern.search(_as_text(field_value)[:MAX_MATCH_INPUT_LENGTH]))
        if operator in (
            ConditionOperator.GREATER_THAN,
            ConditionOperator.GREATER_EQUAL,
            ConditionOperator.LESS_THAN,
            ConditionOperator.LESS_EQUAL,
        ):
            left = _as_number(field_value)
            right = _as_number(expected)
            if left is None or right is None:
                return False
            if operator == ConditionOperator.GREATER_THAN:
                return left > right
            if operator == ConditionOperator.GREATER_EQUAL:
                return left >= right
            if operator == ConditionOperator.LESS_THAN:
                return left < right
            return left <= right
    except ValueError as exc:
        # A stored pattern that is too long or invalid (saved before the checks existed).
        logger.warning("Workflow condition on %s cannot be evaluated: %s", condition.field, exc)
        return False

    logger.warning("Unknown condition operator: %s", operator)
    return False


def evaluate_conditions(group: ConditionGroup | None, context: dict[str, Any]) -> bool:
    """True when the group is empty, or its conditions hold (ALL for AND, ANY for OR)."""
    if not group or not group.conditions:
        return True
    results = (evaluate_condition(condition, context) for condition in group.conditions)
    if group.operator == "AND":
        return all(results)
    return any(results)


def validate_condition_group(group: ConditionGroup | None, trigger_type: str) -> None:
    """Raise ValueError for a condition that cannot work on this trigger, before saving."""
    from services.workflow_catalog import condition_field_for

    for condition in group.conditions if group else []:
        field = condition_field_for(trigger_type, condition.field)
        if field is None:
            raise ValueError(
                f"Condition field '{condition.field}' is not available for trigger {trigger_type}"
            )
        allowed = NUMBER_OPERATORS if field["type"] == "number" else STRING_OPERATORS
        if condition.operator not in allowed:
            raise ValueError(
                f"Operator '{condition.operator.value}' does not apply to the "
                f"{field['type']} field '{condition.field}'"
            )
        if condition.operator == ConditionOperator.MATCHES:
            compile_match_pattern(condition.value, check_safety=True)
        elif condition.operator in (
            ConditionOperator.GREATER_THAN,
            ConditionOperator.GREATER_EQUAL,
            ConditionOperator.LESS_THAN,
            ConditionOperator.LESS_EQUAL,
        ):
            if _as_number(condition.value) is None:
                raise ValueError(
                    f"Operator '{condition.operator.value}' on '{condition.field}' needs a number"
                )
        elif condition.operator in (ConditionOperator.IN, ConditionOperator.NOT_IN):
            if not as_list(condition.value):
                raise ValueError(f"A list condition on '{condition.field}' needs at least one item")
