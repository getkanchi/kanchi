"""Actions are registered once; their parameters are checked when a workflow is saved."""

import pytest

from database import ActionConfigDB
from services.action_executor import ActionExecutor
from services.actions.registry import action_catalog, validate_action
from tests.base import DatabaseTestCase


def test_catalog_describes_every_supported_action():
    catalog = {action["type"]: action for action in action_catalog()}
    assert set(catalog) == set(ActionExecutor.get_supported_actions())
    for action in catalog.values():
        assert action["label"] and action["description"]
        assert all({"name", "label", "kind"} <= set(param) for param in action["params"])


class TestValidateAction(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        self.session.add(
            ActionConfigDB(
                id="slack",
                name="s",
                action_type="slack.notify",
                config={"webhook_url": "https://hooks.slack.com/services/T/B/x"},
            )
        )
        self.session.commit()

    def check(self, action_type, params):
        validate_action(action_type, params, self.session)

    def test_valid_params(self):
        self.check("slack.notify", {"config_id": "slack", "template": "{{task_name}}"})
        self.check("task.retry", {})
        self.check("task.retry", {"delay_seconds": 5, "max_retries": 3})

    def test_errors(self):
        cases = [
            ("nope", {}, "Unsupported action type"),
            ("slack.notify", {"template": "x"}, "Slack webhook is required"),
            ("slack.notify", {"config_id": "slack", "template": "  "}, "Message is required"),
            ("slack.notify", {"config_id": "gone", "template": "x"}, "not found"),
            ("slack.notify", {"config_id": "slack", "template": 5}, "must be text"),
            ("slack.notify", {"config_id": "slack", "template": "x", "color": "pink"}, "one of"),
            (
                "slack.notify",
                {"config_id": "slack", "template": "x", "include_context": "y"},
                "true or false",
            ),
            ("task.retry", {"delay_seconds": -1}, "at least 0"),
            ("task.retry", {"delay_seconds": "soon"}, "must be a number"),
            ("task.retry", {"max_retries": 0}, "at least 1"),
            ("task.retry", {"max_retries": 2.5}, "whole number"),
            ("task.retry", {"max_retries": 101}, "at most 100"),
        ]
        for action_type, params, message in cases:
            with pytest.raises(ValueError, match=message):
                self.check(action_type, params)
