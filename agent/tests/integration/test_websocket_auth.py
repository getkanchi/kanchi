"""WebSocket authentication by first message, client limit and stored-events cap."""

import json
import time

import pytest
from starlette.websockets import WebSocketDisconnect

import api.websocket_routes as ws_routes

BASIC = {
    "auth_enabled": True,
    "auth_basic_enabled": True,
    "basic_auth_username": "admin",
    "basic_auth_password": "correct horse",
}


@pytest.fixture
def connection_manager():
    from app import app_state
    from connection_manager import ConnectionManager

    app_state.connection_manager = ConnectionManager()
    yield app_state.connection_manager
    app_state.connection_manager = None


def access_token(client):
    response = client.post(
        "/api/auth/basic/login", json={"username": "admin", "password": "correct horse"}
    )
    return response.json()["tokens"]["access_token"]


def test_first_message_auth_is_answered_with_auth_ok(make_client, connection_manager):
    client = make_client(**BASIC)
    token = access_token(client)

    with client.websocket_connect("/ws") as ws:
        ws.send_text(json.dumps({"type": "auth", "token": token}))
        assert ws.receive_json() == {"type": "auth_ok"}
        assert ws.receive_json()["status"] == "connected"
        ws.send_text(json.dumps({"type": "ping"}))
        assert ws.receive_json()["type"] == "pong"


@pytest.mark.parametrize(
    "first_message",
    [
        {"type": "auth", "token": "not-a-token"},
        {"type": "ping"},
        "not json",
    ],
)
def test_bad_or_missing_auth_message_closes_with_4401(
    make_client, connection_manager, first_message
):
    client = make_client(**BASIC)

    with pytest.raises(WebSocketDisconnect) as excinfo:
        with client.websocket_connect("/ws") as ws:
            ws.send_text(
                first_message if isinstance(first_message, str) else json.dumps(first_message)
            )
            ws.receive_json()
    assert excinfo.value.code == 4401


def test_no_auth_message_within_the_timeout_closes_with_4401(
    make_client, connection_manager, monkeypatch
):
    monkeypatch.setattr(ws_routes, "WS_AUTH_TIMEOUT_SECONDS", 0.2)
    client = make_client(**BASIC)

    started = time.monotonic()
    with pytest.raises(WebSocketDisconnect) as excinfo:
        with client.websocket_connect("/ws") as ws:
            ws.receive_json()
    assert excinfo.value.code == 4401
    assert time.monotonic() - started < 3


def test_token_in_the_url_still_works_without_auth_ok(make_client, connection_manager):
    client = make_client(**BASIC)
    token = access_token(client)

    with client.websocket_connect(f"/ws?token={token}") as ws:
        assert ws.receive_json()["status"] == "connected"


def test_without_auth_no_message_is_needed_and_auth_is_ignored(make_client, connection_manager):
    client = make_client()

    with client.websocket_connect("/ws") as ws:
        assert ws.receive_json()["status"] == "connected"
        ws.send_text(json.dumps({"type": "auth", "token": "whatever"}))
        ws.send_text(json.dumps({"type": "ping"}))
        assert ws.receive_json()["type"] == "pong"


def test_max_ws_clients_is_enforced(make_client, connection_manager):
    client = make_client(max_clients=1)

    with client.websocket_connect("/ws") as first:
        assert first.receive_json()["status"] == "connected"
        with pytest.raises(WebSocketDisconnect) as excinfo:
            with client.websocket_connect("/ws") as second:
                second.receive_json()
        assert excinfo.value.code == 1013


@pytest.mark.parametrize(
    ("value", "expected"),
    [(None, 1000), (50, 50), (10**9, 1000), (0, 1), (-5, 1), ("abc", 1000), ("20", 20)],
)
def test_stored_events_limit_is_capped(value, expected):
    assert ws_routes.stored_events_limit(value) == expected


def _session_row(session_id, **values):
    from app import app_state
    from database import UserSessionDB

    with app_state.db_manager.get_session() as session:
        row = session.query(UserSessionDB).filter_by(session_id=session_id).one()
        for key, value in values.items():
            setattr(row, key, value)
        session.commit()


def _login(client):
    response = client.post(
        "/api/auth/basic/login", json={"username": "admin", "password": "correct horse"}
    )
    from app import app_state

    token = response.json()["tokens"]["access_token"]
    return token, app_state.auth_manager.decode_access_token(token).session_id


def _connected(client, token):
    ws = client.websocket_connect("/ws").__enter__()
    ws.send_text(json.dumps({"type": "auth", "token": token}))
    assert ws.receive_json() == {"type": "auth_ok"}
    assert ws.receive_json()["status"] == "connected"
    return ws


def test_logout_closes_the_sessions_sockets(make_client, connection_manager):
    client = make_client(**BASIC)
    token, _ = _login(client)
    ws = _connected(client, token)
    try:
        response = client.post("/api/auth/logout", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 204
        with pytest.raises(WebSocketDisconnect) as excinfo:
            ws.receive_json()
        assert excinfo.value.code == 4401
    finally:
        ws.__exit__(None, None, None)


def test_a_socket_closes_when_its_session_ends_elsewhere(
    make_client, connection_manager, monkeypatch
):
    # Signed out by another process, or the refresh token expired: the periodic check.
    monkeypatch.setattr(ws_routes, "WS_SESSION_CHECK_SECONDS", 0.05)
    client = make_client(**BASIC)
    token, session_id = _login(client)
    ws = _connected(client, token)
    try:
        _session_row(session_id, refresh_token_hash=None)
        with pytest.raises(WebSocketDisconnect) as excinfo:
            ws.receive_json()
        assert excinfo.value.code == 4401
    finally:
        ws.__exit__(None, None, None)


def test_a_socket_closes_when_its_session_reaches_its_end(make_client, connection_manager):
    # The refresh token's expiry never passes the session's maximum lifetime, so this is
    # also the absolute end. The check sleeps until then, not a whole interval.
    from datetime import UTC, datetime, timedelta

    client = make_client(**BASIC)
    token, session_id = _login(client)
    _session_row(session_id, refresh_token_expires_at=datetime.now(UTC) + timedelta(seconds=1))
    ws = _connected(client, token)
    started = time.monotonic()
    try:
        with pytest.raises(WebSocketDisconnect) as excinfo:
            ws.receive_json()
        assert excinfo.value.code == 4401
        assert time.monotonic() - started < 10
    finally:
        ws.__exit__(None, None, None)


def test_a_live_session_keeps_its_socket(make_client, connection_manager, monkeypatch):
    monkeypatch.setattr(ws_routes, "WS_SESSION_CHECK_SECONDS", 0.05)
    client = make_client(**BASIC)
    token, _ = _login(client)
    with client.websocket_connect("/ws") as ws:
        ws.send_text(json.dumps({"type": "auth", "token": token}))
        assert ws.receive_json() == {"type": "auth_ok"}
        assert ws.receive_json()["status"] == "connected"
        time.sleep(0.3)
        ws.send_text(json.dumps({"type": "ping"}))
        assert ws.receive_json()["type"] == "pong"
