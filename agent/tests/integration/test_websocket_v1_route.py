"""Version 1 replies of /ws, unchanged since before protocol version 2 existed.

The shapes asserted here were read from the server before the per-client queues landed;
a version 1 browser tab left open across an upgrade must keep working.
"""

import json

import pytest

from models import TaskEvent


@pytest.fixture
def connection_manager():
    from app import app_state
    from connection_manager import ConnectionManager

    app_state.connection_manager = ConnectionManager()
    yield app_state.connection_manager
    app_state.connection_manager = None


def keys_and_types(message: dict) -> dict:
    return {key: type(value).__name__ for key, value in message.items()}


def test_v1_control_replies_keep_their_shape(make_client, connection_manager, monkeypatch):
    from services import TaskService

    stored = [
        TaskEvent(
            task_id="t-1",
            task_name="app.add",
            event_type="task-succeeded",
            timestamp="2026-11-30T12:00:00+00:00",
        )
    ]
    monkeypatch.setattr(
        TaskService, "get_recent_events", lambda self, limit, page: {"data": stored}
    )
    client = make_client()

    with client.websocket_connect("/ws") as ws:
        welcome = ws.receive_json()
        assert keys_and_types(welcome) == {
            "status": "str",
            "timestamp": "str",
            "message": "str",
            "total_connections": "int",
        }
        assert welcome["status"] == "connected"
        assert welcome["message"] == "Connected to Celery Event Monitor"
        assert welcome["total_connections"] == 1

        ws.send_text(json.dumps({"type": "ping"}))
        assert keys_and_types(ws.receive_json()) == {"type": "str", "timestamp": "str"}

        ws.send_text(json.dumps({"type": "get_stored", "limit": 5}))
        event = ws.receive_json()
        assert event["task_id"] == "t-1"
        assert event["event_type"] == "task-succeeded"
        assert ws.receive_json() == {
            "type": "stored_events_sent",
            "count": 1,
            "timestamp": ws_timestamp_placeholder(),
        }

        ws.send_text(json.dumps({"type": "set_mode", "mode": "static"}))
        assert ws.receive_json()["task_id"] == "t-1"
        mode = ws.receive_json()
        assert keys_and_types(mode) == {
            "type": "str",
            "mode": "str",
            "timestamp": "str",
            "events_count": "int",
        }
        assert (mode["type"], mode["mode"], mode["events_count"]) == ("mode_changed", "static", 1)

        ws.send_text(json.dumps({"type": "set_mode", "mode": "live"}))
        mode = ws.receive_json()
        assert (mode["type"], mode["mode"], mode["events_count"]) == ("mode_changed", "live", None)

        ws.send_text(json.dumps({"type": "subscribe", "filters": {"task_names": ["app.add"]}}))
        subscribed = ws.receive_json()
        assert keys_and_types(subscribed) == {
            "status": "str",
            "filters": "dict",
            "timestamp": "str",
        }
        assert subscribed["status"] == "acknowledged"
        assert subscribed["filters"] == {"task_names": ["app.add"]}


class ws_timestamp_placeholder:  # noqa: N801 - reads like a value in the assertion
    """Equal to any ISO timestamp string."""

    def __eq__(self, other):
        return isinstance(other, str) and other[:2] == "20" and "T" in other


def test_v1_stored_events_use_the_same_filter_as_live_events(
    make_client, connection_manager, monkeypatch
):
    """Before, any subscribe filter made get_stored and static mode send nothing at all."""
    from services import TaskService

    stored = [
        TaskEvent(
            task_id=task_id,
            task_name=name,
            event_type="task-succeeded",
            timestamp="2026-11-30T12:00:00+00:00",
        )
        for task_id, name in (("t-1", "app.add"), ("t-2", "app.other"))
    ]
    monkeypatch.setattr(
        TaskService, "get_recent_events", lambda self, limit, page: {"data": stored}
    )
    client = make_client()

    with client.websocket_connect("/ws") as ws:
        ws.receive_json()
        ws.send_text(json.dumps({"type": "subscribe", "filters": {"task_names": ["app.add"]}}))
        ws.receive_json()
        ws.send_text(json.dumps({"type": "get_stored", "limit": 5}))
        assert ws.receive_json()["task_id"] == "t-1"
        second = ws.receive_json()
        assert second.get("count") == 1, second
