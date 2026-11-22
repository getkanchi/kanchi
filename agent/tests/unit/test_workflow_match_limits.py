"""The "matches" operator runs bounded regular expressions on bounded input."""

from unittest.mock import Mock

import pytest

from models import (
    ActionConfig,
    Condition,
    ConditionGroup,
    ConditionOperator,
    TriggerConfig,
    WorkflowCreateRequest,
    WorkflowDefinition,
)
from services.workflow_engine import WorkflowEngine
from services.workflow_service import (
    MAX_MATCH_INPUT_LENGTH,
    MAX_MATCH_PATTERN_LENGTH,
    WorkflowService,
)
from tests.base import DatabaseTestCase


def workflow(pattern):
    return WorkflowDefinition(
        id="w",
        name="w",
        trigger=TriggerConfig(type="task.failed"),
        conditions=ConditionGroup(
            conditions=[
                Condition(field="exception", operator=ConditionOperator.MATCHES, value=pattern)
            ]
        ),
        actions=[],
    )


def test_input_is_truncated_before_matching():
    engine = WorkflowEngine(db_manager=Mock())
    tail_match = "a" * MAX_MATCH_INPUT_LENGTH + "Timeout"

    assert engine._evaluate_conditions(workflow("Timeout"), {"exception": "x Timeout"})
    assert not engine._evaluate_conditions(workflow("Timeout"), {"exception": tail_match})


def test_overlong_stored_pattern_does_not_match():
    engine = WorkflowEngine(db_manager=Mock())
    pattern = "a" * (MAX_MATCH_PATTERN_LENGTH + 1)

    assert not engine._evaluate_conditions(workflow(pattern), {"exception": pattern})


class TestMatchPatternValidation(DatabaseTestCase):
    def create(self, pattern):
        return WorkflowService(self.session).create_workflow(
            WorkflowCreateRequest(
                name="w",
                trigger=TriggerConfig(type="task.failed"),
                conditions=ConditionGroup(
                    conditions=[
                        Condition(
                            field="exception", operator=ConditionOperator.MATCHES, value=pattern
                        )
                    ]
                ),
                actions=[ActionConfig(type="task.retry", params={})],
            )
        )

    def test_valid_pattern_is_saved(self):
        self.assertEqual(self.create("Timeout|Connection").name, "w")

    def test_overlong_pattern_is_rejected(self):
        with pytest.raises(ValueError, match="at most"):
            self.create("a" * (MAX_MATCH_PATTERN_LENGTH + 1))

    def test_invalid_pattern_is_rejected(self):
        with pytest.raises(ValueError, match="Invalid regular expression"):
            self.create("(unclosed")
