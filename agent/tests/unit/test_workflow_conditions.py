"""Every condition operator does what its label says, for text, numbers, lists and booleans."""

import time

import pytest

from models import Condition, ConditionGroup, ConditionOperator
from services.workflow_catalog import condition_fields_for
from services.workflow_conditions import (
    MAX_MATCH_INPUT_LENGTH,
    check_pattern_is_safe,
    evaluate_condition,
    evaluate_conditions,
    validate_condition_group,
)

Op = ConditionOperator


def holds(field_value, operator, value, field="f"):
    context = {} if field_value is ... else {field: field_value}
    return evaluate_condition(Condition(field=field, operator=operator, value=value), context)


@pytest.mark.parametrize(
    ("field_value", "operator", "value", "expected"),
    [
        # equals / not_equals: text
        ("tasks.pay", Op.EQUALS, "tasks.pay", True),
        ("tasks.pay", Op.EQUALS, "tasks.Pay", False),
        ("tasks.pay", Op.NOT_EQUALS, "tasks.pay", False),
        ("tasks.pay", Op.NOT_EQUALS, "other", True),
        # equals / not_equals: numbers typed as text in the builder
        (3, Op.EQUALS, "3", True),
        (3, Op.EQUALS, "3.0", True),
        (3.5, Op.EQUALS, "3.5", True),
        (3, Op.EQUALS, 3, True),
        (3, Op.EQUALS, "4", False),
        (3, Op.NOT_EQUALS, "3", False),
        (0, Op.EQUALS, "0", True),
        ("007", Op.EQUALS, "7", True),
        # equals: booleans
        (True, Op.EQUALS, "true", True),
        (True, Op.EQUALS, "1", True),
        (False, Op.EQUALS, "false", True),
        (False, Op.EQUALS, "true", False),
        (True, Op.EQUALS, "maybe", False),
        # in / not_in: comma-separated text and lists, exact items only
        ("high", Op.IN, "high, low", True),
        ("low", Op.IN, "high,low", True),
        ("hig", Op.IN, "high,low", False),
        ("igh", Op.IN, "high", False),
        ("high", Op.IN, ["high", "low"], True),
        ("hig", Op.IN, ["high"], False),
        (2, Op.IN, "1, 2, 3", True),
        (2, Op.IN, [1, 3], False),
        (2.0, Op.IN, ["2"], True),
        ("high", Op.NOT_IN, "high,low", False),
        ("hig", Op.NOT_IN, "high,low", True),
        (5, Op.NOT_IN, "1,2", True),
        # contains / starts_with / ends_with: text, case-sensitive
        ("ValueError('bad')", Op.CONTAINS, "bad", True),
        ("ValueError('bad')", Op.CONTAINS, "Bad", False),
        ("tasks.billing.pay", Op.STARTS_WITH, "tasks.billing", True),
        ("tasks.billing.pay", Op.STARTS_WITH, "billing", False),
        ("tasks.billing.pay", Op.ENDS_WITH, ".pay", True),
        ("tasks.billing.pay", Op.ENDS_WITH, "billing", False),
        (12345, Op.CONTAINS, "234", True),
        # comparisons: numeric only
        (5, Op.GREATER_THAN, "3", True),
        (3, Op.GREATER_THAN, "3", False),
        (3, Op.GREATER_EQUAL, "3", True),
        (2.5, Op.LESS_THAN, 3, True),
        (3, Op.LESS_THAN, "3", False),
        (3, Op.LESS_EQUAL, "3", True),
        ("10", Op.GREATER_THAN, "9", True),  # numeric, not "10" < "9" as text
        ("abc", Op.GREATER_THAN, "1", False),
        (5, Op.GREATER_THAN, "abc", False),
        (True, Op.GREATER_THAN, 0, False),
        (float("nan"), Op.LESS_THAN, 1, False),
        # matches: regular expression search
        ("ConnectionError: timeout after 30s", Op.MATCHES, r"timeout after \d+s", True),
        ("ok", Op.MATCHES, r"^fail", False),
        (42, Op.MATCHES, r"^4\d$", True),
    ],
)
def test_operator(field_value, operator, value, expected):
    assert holds(field_value, operator, value) is expected


@pytest.mark.parametrize("operator", list(Op))
def test_a_missing_field_satisfies_only_the_negative_operators(operator):
    expected = operator in (Op.NOT_EQUALS, Op.NOT_IN)
    assert holds(..., operator, "x" if operator != Op.MATCHES else "x") is expected
    assert holds(None, operator, "x") is expected


def test_invalid_stored_pattern_is_false_not_an_error():
    assert holds("abc", Op.MATCHES, "(unclosed") is False


def test_match_input_is_capped():
    tail = "x" * MAX_MATCH_INPUT_LENGTH + "needle"
    assert holds(tail, Op.MATCHES, "needle") is False
    assert holds("needle" + tail, Op.MATCHES, "needle") is True


def test_groups_combine_with_all_or_any():
    yes = Condition(field="a", operator=Op.EQUALS, value="1")
    no = Condition(field="a", operator=Op.EQUALS, value="2")
    context = {"a": 1}
    assert evaluate_conditions(None, context)
    assert evaluate_conditions(ConditionGroup(operator="AND", conditions=[]), context)
    assert evaluate_conditions(ConditionGroup(operator="AND", conditions=[yes, yes]), context)
    assert not evaluate_conditions(ConditionGroup(operator="AND", conditions=[yes, no]), context)
    assert evaluate_conditions(ConditionGroup(operator="OR", conditions=[no, yes]), context)
    assert not evaluate_conditions(ConditionGroup(operator="OR", conditions=[no, no]), context)


# ==================== Regular expression safety ====================


@pytest.mark.parametrize(
    "pattern",
    [
        r"(a+)+$",
        r"(\w*\s?)*x",
        r"(?:a*)*",
        r"(a|aa)+",
        r"(x+x+)+y",
        r"(a)\1",
        r"a*b*c*d*",
        r"(?>a+)+",
    ],
)
def test_catastrophic_patterns_are_refused(pattern):
    with pytest.raises(ValueError):
        check_pattern_is_safe(pattern)


@pytest.mark.parametrize(
    "pattern",
    [
        "Timeout",
        r"^tasks\.billing\.",
        r"(Connection|Timeout)Error",
        r"timeout after \d+s",
        r".*foo.*",
        r"(?:ab)+",
        r"x{2,5}",
        r"[A-Z]\w+Error: .+",
    ],
)
def test_ordinary_patterns_are_accepted(pattern):
    check_pattern_is_safe(pattern)


def test_accepted_patterns_finish_quickly_on_hostile_input():
    hostile = "a" * MAX_MATCH_INPUT_LENGTH
    for pattern in [r".*foo.*", r"a.*b.*c", r"(?:ab)+$", r"\w+@\w+\.com"]:
        check_pattern_is_safe(pattern)
        started = time.monotonic()
        holds(hostile, Op.MATCHES, pattern)
        assert time.monotonic() - started < 1.0, pattern


# ==================== Validation when saving ====================


def group(*conditions):
    return ConditionGroup(conditions=[Condition(**c) for c in conditions])


def test_save_refuses_a_field_the_trigger_does_not_provide():
    with pytest.raises(ValueError, match="not available for trigger task.failed"):
        validate_condition_group(
            group({"field": "runtime", "operator": "gt", "value": 5}), "task.failed"
        )
    with pytest.raises(ValueError, match="not available"):
        validate_condition_group(
            group({"field": "task_name", "operator": "equals", "value": "x"}), "worker.offline"
        )
    with pytest.raises(ValueError, match="not available"):
        validate_condition_group(
            group({"field": "hostname", "operator": "equals", "value": "x"}), "task.sent"
        )


def test_save_refuses_operators_that_do_not_fit_the_field_type():
    with pytest.raises(ValueError, match="does not apply"):
        validate_condition_group(
            group({"field": "retries", "operator": "contains", "value": "1"}), "task.failed"
        )
    with pytest.raises(ValueError, match="does not apply"):
        validate_condition_group(
            group({"field": "task_name", "operator": "gt", "value": "1"}), "task.failed"
        )


def test_save_refuses_bad_values():
    with pytest.raises(ValueError, match="needs a number"):
        validate_condition_group(
            group({"field": "retries", "operator": "gt", "value": "many"}), "task.failed"
        )
    with pytest.raises(ValueError, match="at least one item"):
        validate_condition_group(
            group({"field": "queue", "operator": "in", "value": " , "}), "task.failed"
        )
    with pytest.raises(ValueError, match="exponential"):
        validate_condition_group(
            group({"field": "exception", "operator": "matches", "value": "(a+)+"}), "task.failed"
        )


def test_save_accepts_every_offered_field_with_every_operator_of_its_type():
    from services.workflow_conditions import NUMBER_OPERATORS, STRING_OPERATORS

    for trigger in ["task.failed", "task.succeeded", "task.orphaned", "worker.offline"]:
        for field in condition_fields_for(trigger):
            operators = NUMBER_OPERATORS if field["type"] == "number" else STRING_OPERATORS
            for operator in operators:
                value = "1" if field["type"] == "number" else "x"
                validate_condition_group(
                    group({"field": field["field"], "operator": operator, "value": value}),
                    trigger,
                )


def test_legacy_fields_stay_valid():
    validate_condition_group(
        group(
            {"field": "state", "operator": "equals", "value": "FAILED"},
            {"field": "event_type", "operator": "equals", "value": "task-failed"},
            {"field": "worker_name", "operator": "equals", "value": "celery@w1"},
        ),
        "task.failed",
    )
