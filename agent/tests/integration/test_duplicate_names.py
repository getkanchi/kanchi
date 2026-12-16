"""A name that is taken answers 409 with a sentence, not 500 (action configs, environments).

Workflow names are not unique, so two workflows may share one.
"""

import uuid

import pytest

WEBHOOK = "https://hooks.slack.com/services/T/B/x"


@pytest.fixture
def client(make_client):
    return make_client()


def config_body(name):
    return {"name": name, "action_type": "slack.notify", "config": {"webhook_url": WEBHOOK}}


def test_a_duplicate_action_configuration_name_is_a_conflict(client):
    name = f"Ops {uuid.uuid4().hex[:6]}"
    first = client.post("/api/action-configs", json=config_body(name))
    assert first.status_code == 201, first.text

    again = client.post("/api/action-configs", json=config_body(name))
    assert again.status_code == 409
    assert again.json()["detail"] == (
        f"An action configuration named {name!r} already exists. Choose another name."
    )

    other = client.post("/api/action-configs", json=config_body(f"{name} 2")).json()
    renamed = client.put(f"/api/action-configs/{other['id']}", json={"name": name})
    assert renamed.status_code == 409
    assert "already exists" in renamed.json()["detail"]
    # The refused rename changed nothing, and the session is usable afterwards.
    assert client.get(f"/api/action-configs/{other['id']}").json()["name"] == f"{name} 2"
    assert (
        client.put(f"/api/action-configs/{other['id']}", json={"name": f"{name} 3"}).status_code
        == 200
    )


def test_a_duplicate_environment_name_is_a_conflict(client):
    name = f"Prod {uuid.uuid4().hex[:6]}"
    first = client.post("/api/environments", json={"name": name, "queue_patterns": ["a"]})
    assert first.status_code == 201, first.text

    again = client.post("/api/environments", json={"name": name, "queue_patterns": ["b"]})
    assert again.status_code == 409
    assert again.json()["detail"] == (
        f"An environment named {name!r} already exists. Choose another name."
    )

    other = client.post("/api/environments", json={"name": f"{name} 2"}).json()
    renamed = client.patch(f"/api/environments/{other['id']}", json={"name": name})
    assert renamed.status_code == 409
    assert client.get(f"/api/environments/{other['id']}").json()["name"] == f"{name} 2"


def test_workflows_may_share_a_name(client):
    body = {
        "name": "Same name",
        "trigger": {"type": "task.failed", "config": {}},
        "actions": [],
    }
    assert client.post("/api/workflows", json=body).status_code in (200, 201)
    assert client.post("/api/workflows", json=body).status_code in (200, 201)
