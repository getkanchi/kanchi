"""Slack webhooks: the stored URL is never returned in full, and no response body is kept."""

import asyncio
import uuid

import pytest

from database import ActionConfigDB
from services.action_config_service import ActionConfigService
from services.actions import slack_action as slack_module
from services.actions.slack_action import SlackActionHandler

SECRET = "https://hooks.slack.com/services/T000/B000/abcdefSECRETtoken9z"


@pytest.fixture
def client(make_client):
    return make_client()


def create(client, url):
    return client.post(
        "/api/action-configs",
        json={
            "name": f"n-{uuid.uuid4()}",
            "action_type": "slack.notify",
            "config": {"webhook_url": url},
        },
    )


@pytest.mark.parametrize(
    ("url", "masked"),
    [
        (SECRET, "https://hooks.slack.com/\u2026en9z"),
        (
            "https://chat.example.test/hooks/abcdSECRETtokenw3x",
            "https://chat.example.test/\u2026nw3x",
        ),
        (
            "http://mattermost.internal:8065/hooks/SECRETtokenq7k",
            "http://mattermost.internal/\u2026nq7k",
        ),
    ],
)
def test_any_receiver_is_accepted_and_masked_with_its_own_host(client, url, masked):
    response = create(client, url)

    assert response.status_code == 201, response.text
    assert response.json()["config"] == {"webhook_url": masked, "webhook_url_set": True}


def test_stored_url_is_never_returned(client):
    created = create(client, SECRET)
    assert created.status_code == 201, created.text
    config_id = created.json()["id"]

    for response in (
        created,
        client.get("/api/action-configs"),
        client.get(f"/api/action-configs/{config_id}"),
    ):
        assert "SECRETtoken" not in response.text

    body = client.get(f"/api/action-configs/{config_id}").json()["config"]
    assert body["webhook_url_set"] is True
    assert body["webhook_url"].endswith("9z")


@pytest.mark.parametrize("update", [{}, {"webhook_url": ""}, "masked"])
def test_missing_or_masked_url_keeps_the_current_one(client, update):
    from app import app_state

    created = create(client, SECRET).json()
    if update == "masked":
        update = {"webhook_url": created["config"]["webhook_url"]}

    new_name = f"renamed-{uuid.uuid4()}"
    response = client.put(
        f"/api/action-configs/{created['id']}", json={"name": new_name, "config": update}
    )

    assert response.status_code == 200, response.text
    with app_state.db_manager.get_session() as session:
        stored = ActionConfigService(session).get_config(created["id"], reveal_secrets=True)
    assert stored.config["webhook_url"] == SECRET
    assert stored.name == new_name


def test_update_replaces_the_url(client):
    from app import app_state

    created = create(client, SECRET).json()
    replacement = "https://hooks.slack.com/services/T1/B1/newtoken"

    accepted = client.put(
        f"/api/action-configs/{created['id']}", json={"config": {"webhook_url": replacement}}
    )

    assert accepted.status_code == 200
    assert accepted.json()["config"]["webhook_url"].endswith("oken")
    with app_state.db_manager.get_session() as session:
        stored = ActionConfigService(session).get_config(created["id"], reveal_secrets=True)
    assert stored.config["webhook_url"] == replacement


class RecordingSession:
    def __init__(self, status=200):
        self.status = status
        self.calls = []

    def __call__(self, *args, **kwargs):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        outer = self

        class Response:
            status = outer.status

            async def text(self):
                return "internal secret body"

            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return False

        return Response()


def run_handler(db_session, url, monkeypatch, status=200):
    config = ActionConfigDB(
        id=str(uuid.uuid4()),
        name=str(uuid.uuid4()),
        action_type="slack.notify",
        config={"webhook_url": url},
    )
    db_session.add(config)
    db_session.commit()
    recorder = RecordingSession(status)
    monkeypatch.setattr(slack_module.aiohttp, "ClientSession", recorder)
    handler = SlackActionHandler(db_session, None)
    result = asyncio.run(
        handler.execute({"task_id": "t"}, {"config_id": config.id, "template": "x"})
    )
    return result, recorder


@pytest.fixture
def db_session(client):
    from app import app_state

    with app_state.db_manager.get_session() as session:
        yield session


def test_send_still_reaches_a_receiver_that_is_not_slack(db_session, monkeypatch):
    url = "http://mattermost.internal:8065/hooks/abc"
    result, recorder = run_handler(db_session, url, monkeypatch)

    assert result.status == "success"
    assert recorder.calls[0][0] == url


def test_failed_send_drops_the_response_body(db_session, monkeypatch):
    result, _ = run_handler(db_session, SECRET, monkeypatch, status=500)

    assert result.status == "failed"
    assert result.error_message == "Slack returned HTTP 500"
    assert "internal secret body" not in result.model_dump_json()


def test_successful_send_masks_the_url_in_its_result(db_session, monkeypatch):
    result, _ = run_handler(db_session, SECRET, monkeypatch)

    assert result.status == "success"
    assert "SECRETtoken" not in result.model_dump_json()


def test_test_endpoint_sends_the_hello_message_to_a_new_url(client, monkeypatch):
    recorder = RecordingSession()
    monkeypatch.setattr(slack_module.aiohttp, "ClientSession", recorder)

    response = client.post("/api/action-configs/test", json={"webhook_url": SECRET})

    assert response.status_code == 200, response.text
    result = response.json()
    assert result["status"] == "success"
    assert result["result"]["message"] == "Hello I am Kanchi"
    assert recorder.calls[0][0] == SECRET
    assert recorder.calls[0][1]["json"]["attachments"][0]["text"] == "Hello I am Kanchi"
    assert "SECRETtoken" not in response.text


def test_test_endpoint_can_use_a_stored_webhook(client, monkeypatch):
    created = create(client, SECRET).json()
    recorder = RecordingSession()
    monkeypatch.setattr(slack_module.aiohttp, "ClientSession", recorder)

    response = client.post("/api/action-configs/test", json={"config_id": created["id"]})

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "success"
    assert recorder.calls[0][0] == SECRET
    assert "SECRETtoken" not in response.text
    assert client.get(f"/api/action-configs/{created['id']}").json()["usage_count"] == 0


def test_test_endpoint_reports_failures_without_leaking_the_response_body(client, monkeypatch):
    recorder = RecordingSession(status=500)
    monkeypatch.setattr(slack_module.aiohttp, "ClientSession", recorder)

    response = client.post("/api/action-configs/test", json={"webhook_url": SECRET})

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "failed"
    assert response.json()["error_message"] == "Slack returned HTTP 500"
    assert "internal secret body" not in response.text
    assert "SECRETtoken" not in response.text


def test_test_endpoint_requires_a_full_webhook_url(client):
    missing = client.post("/api/action-configs/test", json={})
    assert missing.status_code == 400
    assert missing.json()["detail"] == "Webhook URL is required"

    masked = client.post(
        "/api/action-configs/test", json={"webhook_url": "https://hooks.slack.com/\u2026en9z"}
    )
    assert masked.status_code == 400
    assert masked.json()["detail"] == "Enter the full webhook URL to test it"


def test_test_endpoint_rejects_unknown_or_non_slack_config(client):
    missing = client.post("/api/action-configs/test", json={"config_id": "missing"})
    assert missing.status_code == 404

    other = client.post(
        "/api/action-configs",
        json={
            "name": f"other-{uuid.uuid4()}",
            "action_type": "other",
            "config": {},
        },
    ).json()
    response = client.post("/api/action-configs/test", json={"config_id": other["id"]})
    assert response.status_code == 400
    assert response.json()["detail"] == "Action config is not a Slack webhook"
