"""The session router: /init public but inert before sign-in, the rest signed-in only."""

import uuid

import pytest

from database import UserSessionDB

BASIC = {
    "auth_enabled": True,
    "auth_basic_enabled": True,
    "basic_auth_username": "admin",
    "basic_auth_password": "correct horse",
}


@pytest.fixture
def client(make_client):
    return make_client(**BASIC)


def row(session_id):
    from app import app_state

    with app_state.db_manager.get_session() as session:
        return session.get(UserSessionDB, session_id)


def test_init_before_sign_in_creates_no_row(client):
    session_id = str(uuid.uuid4())

    response = client.post("/api/sessions/init", headers={"X-Session-Id": session_id})

    assert response.status_code == 200
    assert response.json()["session_id"] == session_id
    assert row(session_id) is None


def test_init_before_sign_in_does_not_reveal_a_users_preferences(client):
    tokens = client.post(
        "/api/auth/basic/login", json={"username": "admin", "password": "correct horse"}
    ).json()["tokens"]
    headers = {"X-Session-Id": tokens["session_id"]}
    signed_in = {**headers, "Authorization": f"Bearer {tokens['access_token']}"}
    client.patch("/api/sessions/me", json={"preferences": {"secret": "yes"}}, headers=signed_in)

    anonymous = client.post("/api/sessions/init", headers=headers)
    owner = client.post("/api/sessions/init", headers=signed_in)

    assert anonymous.json()["preferences"] == {}
    assert owner.json()["preferences"] == {"secret": "yes"}


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", "/api/sessions/me"),
        ("patch", "/api/sessions/me"),
        ("post", "/api/sessions/me/environment/env-1"),
        ("delete", "/api/sessions/me/environment"),
    ],
)
def test_other_routes_require_sign_in(client, method, path):
    kwargs = {"json": {}} if method == "patch" else {}
    response = getattr(client, method)(path, headers={"X-Session-Id": "s"}, **kwargs)

    assert response.status_code == 401


def test_without_auth_init_still_creates_the_session(make_client):
    client = make_client()
    session_id = str(uuid.uuid4())

    assert (
        client.post("/api/sessions/init", headers={"X-Session-Id": session_id}).status_code == 200
    )
    assert row(session_id) is not None
