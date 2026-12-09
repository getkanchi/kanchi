"""Database work for authentication and WebSocket requests runs off the event loop."""

import asyncio
import json
from datetime import UTC, datetime, timedelta

import pytest

from database import UserSessionDB
from services.auth_service import AuthService

BASIC = {
    "auth_enabled": True,
    "auth_basic_enabled": True,
    "basic_auth_username": "admin",
    "basic_auth_password": "correct horse",
}


def on_event_loop() -> bool:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return False
    return True


@pytest.fixture
def client(make_client):
    return make_client(**BASIC)


def login(client):
    response = client.post(
        "/api/auth/basic/login", json={"username": "admin", "password": "correct horse"}
    )
    return response.json()["tokens"]


def test_token_check_for_http_requests_runs_in_the_thread_pool(client, monkeypatch):
    tokens = login(client)
    seen = []
    original = AuthService.authenticate_access_token

    def recording(self, token):
        seen.append(on_event_loop())
        return original(self, token)

    monkeypatch.setattr(AuthService, "authenticate_access_token", recording)

    assert (
        client.get(
            "/api/environments", headers={"Authorization": f"Bearer {tokens['access_token']}"}
        ).status_code
        == 200
    )
    assert seen == [False]


def test_websocket_auth_and_stored_events_run_in_the_thread_pool(client, monkeypatch):
    from app import app_state
    from connection_manager import ConnectionManager
    from services import TaskService

    app_state.connection_manager = ConnectionManager()
    tokens = login(client)
    seen = {}
    original_auth = AuthService.authenticate_access_token

    def recording_auth(self, token):
        seen["auth"] = on_event_loop()
        return original_auth(self, token)

    def recording_events(self, limit, page):
        seen["events"] = on_event_loop()
        return {"data": []}

    monkeypatch.setattr(AuthService, "authenticate_access_token", recording_auth)
    monkeypatch.setattr(TaskService, "get_recent_events", recording_events)
    try:
        with client.websocket_connect("/ws") as ws:
            ws.send_text(json.dumps({"type": "auth", "token": tokens["access_token"]}))
            assert ws.receive_json() == {"type": "auth_ok"}
            ws.receive_json()
            ws.send_text(json.dumps({"type": "get_stored", "limit": 5}))
            assert ws.receive_json()["type"] == "stored_events_sent"
    finally:
        app_state.connection_manager = None

    assert seen == {"auth": False, "events": False}


def test_last_active_is_written_at_most_once_a_minute(client):
    from app import app_state

    tokens = login(client)
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}

    def last_active():
        with app_state.db_manager.get_session() as session:
            row = session.get(UserSessionDB, tokens["session_id"])
            return row.last_active

    def set_last_active(value):
        with app_state.db_manager.get_session() as session:
            session.get(UserSessionDB, tokens["session_id"]).last_active = value
            session.commit()

    recent = datetime.now(UTC) - timedelta(seconds=10)
    set_last_active(recent)
    client.get("/api/auth/me", headers=headers)
    assert last_active().replace(tzinfo=UTC) == recent.replace(microsecond=recent.microsecond)

    stale = datetime.now(UTC) - timedelta(minutes=5)
    set_last_active(stale)
    client.get("/api/auth/me", headers=headers)
    assert last_active().replace(tzinfo=UTC) > stale + timedelta(minutes=4)
