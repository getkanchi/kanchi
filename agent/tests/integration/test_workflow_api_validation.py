"""Saving a workflow validates it, and the test endpoints work over HTTP."""

import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest


@pytest.fixture
def client(make_client):
    return make_client()


def slack_config(client, url="https://hooks.slack.com/services/T/B/x"):
    response = client.post(
        "/api/action-configs",
        json={
            "name": f"slack-{uuid.uuid4()}",
            "action_type": "slack.notify",
            "config": {"webhook_url": url},
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def workflow(actions, trigger="task.failed", conditions=None, **extra):
    body = {"name": "w", "trigger": {"type": trigger}, "actions": actions, **extra}
    if conditions is not None:
        body["conditions"] = {"operator": "AND", "conditions": conditions}
    return body


def test_metadata_describes_actions_and_condition_fields(client):
    data = client.get("/api/workflows/metadata").json()
    actions = {action["type"]: action for action in data["actions"]}
    assert set(actions) == {"slack.notify", "task.retry"}
    slack_params = {p["name"]: p for p in actions["slack.notify"]["params"]}
    assert slack_params["config_id"]["kind"] == "config"
    assert slack_params["config_id"]["config_type"] == "slack.notify"
    assert actions["slack.notify"]["testable"] is True
    assert actions["task.retry"]["testable"] is False
    fields = {f["field"]: f for f in data["condition_fields"]}
    assert "task.failed" in fields["exception"]["triggers"]
    assert "task.failed" not in fields["runtime"]["triggers"]
    assert "state" not in fields and "worker_name" not in fields
    assert "gt" in data["operators"]["number"] and "gt" not in data["operators"]["string"]


@pytest.mark.parametrize(
    ("body", "message"),
    [
        (workflow([{"type": "email.send", "params": {}}]), "Unsupported action type"),
        (workflow([{"type": "slack.notify", "params": {}}]), "Slack webhook is required"),
        (
            workflow(
                [{"type": "slack.notify", "params": {"config_id": "missing", "template": "x"}}]
            ),
            "action config not found",
        ),
        (
            workflow([{"type": "task.retry", "params": {"delay_seconds": "soon"}}]),
            "must be a number",
        ),
        (
            workflow([{"type": "task.retry", "params": {"delay_seconds": -1}}]),
            "must be at least 0",
        ),
        (
            workflow([{"type": "task.retry", "params": {"max_retries": 500}}]),
            "must be at most 100",
        ),
        (workflow([], trigger="task.exploded"), "Unsupported trigger type"),
        (
            workflow(
                [{"type": "task.retry", "params": {}}],
                conditions=[{"field": "runtime", "operator": "gt", "value": 1}],
            ),
            "not available for trigger task.failed",
        ),
        (
            workflow(
                [{"type": "task.retry", "params": {}}],
                conditions=[{"field": "exception", "operator": "matches", "value": "(a+)+"}],
            ),
            "exponential",
        ),
        (workflow([{"type": "task.retry", "params": {}}], cooldown_seconds=-5), "negative"),
    ],
)
def test_invalid_workflows_are_refused_with_400(client, body, message):
    response = client.post("/api/workflows", json=body)
    assert response.status_code == 400, response.text
    assert message in response.json()["detail"]


def test_action_config_of_the_wrong_type_is_refused(client):
    other = client.post(
        "/api/action-configs",
        json={"name": f"other-{uuid.uuid4()}", "action_type": "pager.notify", "config": {}},
    )
    assert other.status_code == 201, other.text
    response = client.post(
        "/api/workflows",
        json=workflow(
            [
                {
                    "type": "slack.notify",
                    "params": {"config_id": other.json()["id"], "template": "x"},
                }
            ]
        ),
    )
    assert response.status_code == 400
    assert "not slack.notify" in response.json()["detail"]


def test_update_is_validated_too(client):
    created = client.post(
        "/api/workflows", json=workflow([{"type": "task.retry", "params": {}}])
    ).json()
    response = client.put(
        f"/api/workflows/{created['id']}",
        json={"actions": [{"type": "slack.notify", "params": {"template": "x"}}]},
    )
    assert response.status_code == 400
    assert response.json()["detail"].startswith("Action 1: Slack Notification")


def test_valid_workflow_with_each_action_is_saved(client):
    slack = slack_config(client)
    response = client.post(
        "/api/workflows",
        json=workflow(
            [
                {
                    "type": "slack.notify",
                    "params": {"config_id": slack, "template": "{{task_name}}"},
                },
                {"type": "task.retry", "params": {"delay_seconds": 10, "max_retries": 3}},
            ],
            conditions=[
                {"field": "queue", "operator": "in", "value": "billing, payments"},
                {"field": "retries", "operator": "lt", "value": "3"},
            ],
        ),
    )
    assert response.status_code == 201, response.text


# ==================== Test sends ====================


class Receiver:
    """A local HTTP endpoint that records the bodies POSTed to it."""

    def __init__(self):
        receiver = self
        self.bodies: list[bytes] = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                receiver.bodies.append(self.rfile.read(length))
                self.send_response(200)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"ok")

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/hook"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(5)


@pytest.fixture
def receiver():
    with Receiver() as running:
        yield running


def test_slack_test_send_reaches_the_receiver(client, receiver):
    slack = slack_config(client, receiver.url)
    result = client.post(
        "/api/workflows/actions/test",
        json={"type": "slack.notify", "params": {"config_id": slack, "template": "hello"}},
    ).json()
    assert result["status"] == "success", result
    assert len(receiver.bodies) == 1
    assert b"hello" in receiver.bodies[0]


def test_retry_cannot_be_test_sent(client):
    response = client.post("/api/workflows/actions/test", json={"type": "task.retry", "params": {}})
    assert response.status_code == 400


def test_workflow_test_run_runs_actions_only_when_asked(client, receiver):
    slack = slack_config(client, receiver.url)
    created = client.post(
        "/api/workflows",
        json=workflow(
            [
                {"type": "slack.notify", "params": {"config_id": slack, "template": "ran"}},
                {"type": "task.retry", "params": {}},
            ],
            conditions=[{"field": "task_name", "operator": "starts_with", "value": "tasks.pay"}],
        ),
    ).json()

    dry = client.post(f"/api/workflows/{created['id']}/test", json={"task_name": "tasks.pay"})
    assert dry.json()["conditions_met"] is True
    assert "action_results" not in dry.json()
    assert receiver.bodies == []

    miss = client.post(
        f"/api/workflows/{created['id']}/test?run_actions=true", json={"task_name": "other"}
    )
    assert miss.json()["conditions_met"] is False
    assert receiver.bodies == []

    run = client.post(
        f"/api/workflows/{created['id']}/test?run_actions=true", json={"task_name": "tasks.pay.x"}
    ).json()
    assert [r["status"] for r in run["action_results"]] == ["success", "skipped"]
    assert len(receiver.bodies) == 1
    executions = client.get(f"/api/workflows/{created['id']}/executions").json()
    assert executions == []


def test_sample_fields_follow_the_values_given():
    from api.workflow_routes import sample_context

    context = sample_context(
        "task.failed",
        {"task_id": "t-9", "exception": "KeyError('x')", "hostname": "celery@w9"},
    )
    assert context["root_id"] == "t-9"
    assert context["exception_type"] == "KeyError"
    assert context["worker_name"] == "celery@w9"
    assert context["state"] == "FAILED"
