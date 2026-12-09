"""Protocol version 2 over /ws: hello, environment, ping, removed messages, auth unchanged."""

import json

import pytest

from models import TaskEvent, WorkerEvent

BASIC = {
    "auth_enabled": True,
    "auth_basic_enabled": True,
    "basic_auth_username": "admin",
    "basic_auth_password": "correct horse",
}


@pytest.fixture
def connection_manager():
    from app import app_state
    from connection_manager import ConnectionManager, DeliverySettings

    app_state.connection_manager = ConnectionManager(DeliverySettings(batch_interval=0.01))
    yield app_state.connection_manager
    app_state.connection_manager = None


def messages(ws, count):
    """The next `count` messages (None: the next frame's), batches unpacked."""
    out = []
    while not out or (count is not None and len(out) < count):
        frame = ws.receive_json()
        assert frame["type"] == "batch", frame
        out.extend(frame["messages"])
    assert count is None or len(out) == count, out
    return out


def task(task_id, routing_key):
    return TaskEvent(
        task_id=task_id,
        task_name="app.t",
        event_type="task-started",
        timestamp="2026-12-01T12:00:00+00:00",
        routing_key=routing_key,
        hostname="celery@w",
    )


def hello(ws, **extra):
    ws.send_text(json.dumps({"type": "hello", "protocol": 2, **extra}))
    reply = ws.receive_json()
    assert reply["type"] == "hello_ok", reply
    return reply


def test_hello_switches_to_batches_filtered_by_environment(make_client, connection_manager):
    client = make_client()

    with client.websocket_connect("/ws") as ws:
        assert ws.receive_json()["status"] == "connected"
        reply = hello(ws, environment={"id": "e", "name": "Prod", "queue_patterns": ["prod-*"]})
        assert reply == {
            "type": "hello_ok",
            "protocol": 2,
            "environment": {"queue_patterns": ["prod-*"], "worker_patterns": []},
            "batch_interval_ms": 10,
            "heartbeat_interval_ms": 15000,
        }

        connection_manager.queue_broadcast(task("t-dev", "dev-q"))
        connection_manager.queue_broadcast(task("t-prod", "prod-q"))
        ws.send_text(json.dumps({"type": "ping"}))
        # The pong and the event take different paths; their relative order is not fixed.
        received = []
        while len(received) < 2:
            received.extend(messages(ws, None))
        assert sorted(m.get("task_id") or m["type"] for m in received) == ["pong", "t-prod"]

        ws.send_text(json.dumps({"type": "set_environment", "environment": None}))
        assert messages(ws, 1) == [{"type": "environment_set", "environment": None}]
        connection_manager.queue_worker_broadcast(
            WorkerEvent(
                hostname="dev-w", event_type="worker-online", timestamp="2026-12-01T12:00:00Z"
            )
        )
        assert messages(ws, 1)[0]["hostname"] == "dev-w"


def test_a_later_protocol_is_answered_with_the_highest_the_server_speaks(
    make_client, connection_manager
):
    client = make_client()

    with client.websocket_connect("/ws") as ws:
        ws.receive_json()
        assert hello(ws, protocol=3)["protocol"] == 2


@pytest.mark.parametrize(
    ("message", "error"),
    [
        ({"type": "hello", "protocol": 1}, "unsupported_protocol"),
        ({"type": "hello", "protocol": "2"}, "unsupported_protocol"),
        ({"type": "hello", "protocol": 2, "environment": "prod"}, "invalid_environment"),
    ],
)
def test_a_bad_hello_leaves_the_client_on_version_1(
    make_client, connection_manager, message, error
):
    client = make_client()

    with client.websocket_connect("/ws") as ws:
        ws.receive_json()
        ws.send_text(json.dumps(message))
        reply = ws.receive_json()
        assert (reply["type"], reply["error"]) == ("error", error)
        ws.send_text(json.dumps({"type": "ping"}))
        assert ws.receive_json()["type"] == "pong"  # a version 1 frame, not a batch


@pytest.mark.parametrize(
    ("message", "error"),
    [
        ({"type": "set_mode", "mode": "static"}, "unsupported_message"),
        ({"type": "subscribe", "filters": {}}, "unsupported_message"),
        ({"type": "get_stored", "limit": 5}, "unsupported_message"),
        ({"type": "hello", "protocol": 2}, "already_negotiated"),
        ({"type": "set_environment", "environment": {"queue_patterns": 1}}, "invalid_environment"),
        ({"type": "set_environment"}, "invalid_environment"),
    ],
)
def test_version_2_refuses_removed_and_invalid_messages(
    make_client, connection_manager, message, error
):
    client = make_client()

    with client.websocket_connect("/ws") as ws:
        ws.receive_json()
        hello(ws)
        ws.send_text(json.dumps(message))
        reply = messages(ws, 1)[0]
        assert (reply["type"], reply["error"]) == ("error", error)
        # The stream stays on.
        connection_manager.queue_broadcast(task("t-1", "q"))
        assert messages(ws, 1)[0]["task_id"] == "t-1"


def test_authentication_comes_before_hello(make_client, connection_manager):
    client = make_client(**BASIC)
    token = client.post(
        "/api/auth/basic/login", json={"username": "admin", "password": "correct horse"}
    ).json()["tokens"]["access_token"]

    with client.websocket_connect("/ws") as ws:
        ws.send_text(json.dumps({"type": "auth", "token": token}))
        assert ws.receive_json() == {"type": "auth_ok"}
        assert ws.receive_json()["status"] == "connected"
        hello(ws)
        ws.send_text(json.dumps({"type": "auth", "token": token}))  # ignored, as in version 1
        ws.send_text(json.dumps({"type": "ping"}))
        assert messages(ws, 1)[0]["type"] == "pong"
