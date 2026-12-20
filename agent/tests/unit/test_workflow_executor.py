"""WorkflowExecutor, ActionExecutor and the Slack handler, without the engine around them."""

import asyncio
import uuid

import pytest

from database import ActionConfigDB, WorkflowDB, WorkflowExecutionDB
from models import ActionConfig, ActionResult, TriggerConfig, WorkflowDefinition
from services.action_executor import ActionExecutor
from services.actions import registry
from services.actions import slack_action as slack_module
from services.actions.base import ActionHandler
from services.actions.registry import ActionSpec
from services.actions.slack_action import SlackActionHandler
from services.workflow_executor import WorkflowExecutor
from services.workflow_service import INTERRUPTED_MESSAGE
from tests.base import DatabaseTestCase


class Scripted(ActionHandler):
    """Behaves as params say: fail, raise, sleep."""

    calls: list[str] = []

    async def execute(self, context, params):
        Scripted.calls.append(params.get("name", "?"))
        if params.get("raise"):
            raise RuntimeError("boom")
        if params.get("sleep"):
            await asyncio.sleep(params["sleep"])
        return ActionResult(
            action_type="test.scripted",
            status="failed" if params.get("fail") else "success",
            error_message="nope" if params.get("fail") else None,
        )

    def validate_params(self, params):
        return True, ""


@pytest.fixture(autouse=True)
def scripted(monkeypatch):
    Scripted.calls = []
    monkeypatch.setitem(
        registry._BY_TYPE,
        "test.scripted",
        ActionSpec(type="test.scripted", label="S", description="", category="t", handler=Scripted),
    )


class TestActionExecutor(DatabaseTestCase):
    def run_action(self, action_type, params, timeout=5.0):
        executor = ActionExecutor(self.session, None, timeout=timeout)
        return asyncio.run(executor.execute(action_type, {}, params))

    def test_unknown_type_fails(self):
        result = self.run_action("nope.nothing", {})
        assert result.status == "failed"
        assert "Unknown action type" in result.error_message

    def test_handler_exception_becomes_a_failed_result(self):
        result = self.run_action("test.scripted", {"raise": True})
        assert (result.status, result.error_message) == ("failed", "boom")

    def test_slow_action_times_out(self):
        result = self.run_action("test.scripted", {"sleep": 5}, timeout=0.05)
        assert result.status == "failed"
        assert "timed out" in result.error_message


class TestWorkflowExecutor(DatabaseTestCase):
    def workflow(self, *actions):
        workflow_id = str(uuid.uuid4())
        self.session.add(
            WorkflowDB(
                id=workflow_id,
                name="w",
                enabled=True,
                trigger_type="task.failed",
                trigger_config={},
                actions=[],
                priority=100,
            )
        )
        self.session.commit()
        return WorkflowDefinition(
            id=workflow_id,
            name="w",
            trigger=TriggerConfig(type="task.failed"),
            actions=[ActionConfig(type="test.scripted", **a) for a in actions],
        )

    def execute(self, workflow, inflight=None):
        executor = WorkflowExecutor(self.session, None, inflight=inflight)
        execution_id = asyncio.run(executor.execute_workflow(workflow, {"task_id": "t"}))
        return self.session.get(WorkflowExecutionDB, execution_id)

    def test_actions_run_in_order_and_are_recorded(self):
        row = self.execute(self.workflow({"params": {"name": "a"}}, {"params": {"name": "b"}}))
        assert Scripted.calls == ["a", "b"]
        assert row.status == "completed"
        assert [a["status"] for a in row.actions_executed] == ["success", "success"]
        workflow_db = self.session.get(WorkflowDB, row.workflow_id)
        assert (workflow_db.execution_count, workflow_db.success_count) == (1, 1)
        assert workflow_db.last_executed_at is not None

    def test_a_run_is_counted_but_is_not_a_change_to_the_workflow(self):
        workflow = self.workflow({"params": {"name": "a", "fail": True}})
        changed = self.session.get(WorkflowDB, workflow.id).updated_at
        self.execute(workflow)
        self.execute(workflow)
        workflow_db = self.session.get(WorkflowDB, workflow.id)
        counts = (workflow_db.execution_count, workflow_db.success_count, workflow_db.failure_count)
        assert counts == (2, 0, 2)
        assert workflow_db.last_executed_at is not None
        # "Changed" on the workflow's page is when someone edited it, not when it last ran.
        assert workflow_db.updated_at == changed

    def test_failure_stops_unless_continue_on_failure(self):
        row = self.execute(
            self.workflow(
                {"params": {"name": "a", "fail": True}, "continue_on_failure": False},
                {"params": {"name": "b"}},
            )
        )
        assert Scripted.calls == ["a"]
        assert row.status == "failed"
        assert "nope" in row.error_message

    def test_continue_on_failure_runs_the_rest_but_the_execution_failed(self):
        row = self.execute(
            self.workflow(
                {"params": {"name": "a", "fail": True}, "continue_on_failure": True},
                {"params": {"name": "b"}},
            )
        )
        assert Scripted.calls == ["a", "b"]
        assert row.status == "failed"
        workflow_db = self.session.get(WorkflowDB, row.workflow_id)
        assert workflow_db.failure_count == 1

    def test_cancellation_marks_the_execution_interrupted(self):
        workflow = self.workflow({"params": {"name": "a", "sleep": 10}})
        inflight: set[int] = set()

        async def cancel_soon():
            task = asyncio.ensure_future(
                WorkflowExecutor(self.session, None, inflight=inflight).execute_workflow(
                    workflow, {"task_id": "t"}
                )
            )
            await asyncio.sleep(0.05)
            assert inflight
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

        asyncio.run(cancel_soon())
        row = self.session.query(WorkflowExecutionDB).one()
        assert (row.status, row.error_message) == ("failed", INTERRUPTED_MESSAGE)
        assert not inflight


class FakeSlack:
    def __init__(self, status=200):
        self.status = status
        self.posts = []

    def __call__(self, *args, **kwargs):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def post(self, url, **kwargs):
        self.posts.append((url, kwargs))
        status = self.status

        class Response:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return False

        Response.status = status
        return Response()


class TestSlackHandler(DatabaseTestCase):
    URL = "https://hooks.slack.com/services/T/B/secretTOKEN"

    def setUp(self):
        super().setUp()
        self.session.add(
            ActionConfigDB(
                id="slack", name="s", action_type="slack.notify", config={"webhook_url": self.URL}
            )
        )
        self.session.commit()

    def send(self, params, context=None, status=200):
        fake = FakeSlack(status)
        original = slack_module.aiohttp.ClientSession
        slack_module.aiohttp.ClientSession = fake
        try:
            result = asyncio.run(
                SlackActionHandler(self.session, None).execute(
                    context or {"task_id": "t-1", "task_name": "tasks.pay", "exception": "E()"},
                    {"config_id": "slack", **params},
                )
            )
        finally:
            slack_module.aiohttp.ClientSession = original
        return result, fake

    def test_template_is_rendered_and_posted(self):
        result, fake = self.send({"template": "{{task_name}} failed: {{exception}}"})
        assert result.status == "success"
        url, kwargs = fake.posts[0]
        assert url == self.URL
        attachment = kwargs["json"]["attachments"][0]
        assert attachment["text"] == "tasks.pay failed: E()"
        titles = [field["title"] for field in attachment["fields"]]
        assert titles[:2] == ["Task ID", "Task Name"]
        assert "secretTOKEN" not in result.model_dump_json()

    def test_context_fields_can_be_left_out(self):
        _, fake = self.send({"template": "x", "include_context": False})
        assert "fields" not in fake.posts[0][1]["json"]["attachments"][0]

    def test_missing_template_or_config(self):
        result, fake = self.send({})
        assert result.status == "failed"
        assert fake.posts == []
        result = asyncio.run(
            SlackActionHandler(self.session, None).execute({}, {"config_id": "x", "template": "t"})
        )
        assert "not found" in result.error_message

    def send_status(self, status):
        fake = FakeSlack(status)
        original = slack_module.aiohttp.ClientSession
        slack_module.aiohttp.ClientSession = fake
        try:
            delivered, error = asyncio.run(
                SlackActionHandler(self.session, None)._send(self.URL, {"text": "x"})
            )
        finally:
            slack_module.aiohttp.ClientSession = original
        return delivered, error, fake

    def test_send_accepts_any_2xx_status(self):
        for status in (200, 201, 202, 204):
            delivered, error, fake = self.send_status(status)
            assert delivered is True
            assert error is None
            assert fake.posts[0][0] == self.URL

    def test_send_fails_on_any_non_2xx_status(self):
        for status in (301, 400, 500):
            delivered, error, _ = self.send_status(status)
            assert delivered is False
            assert error == f"Slack returned HTTP {status}"

    def test_non_200_is_a_failure(self):
        result, _ = self.send({"template": "x"}, status=404)
        assert (result.status, result.error_message) == ("failed", "Slack returned HTTP 404")
