"""A user can end and reuse only their own session."""

import uuid

import pytest

from database import UserDB
from security.auth import AuthManager
from services.auth_service import AuthService

BASIC = {
    "auth_enabled": True,
    "auth_basic_enabled": True,
    "basic_auth_username": "admin",
    "basic_auth_password": "correct horse",
}


@pytest.fixture
def client(make_client):
    return make_client(**BASIC)


def login(client, session_id=None):
    response = client.post(
        "/api/auth/basic/login",
        json={"username": "admin", "password": "correct horse", "session_id": session_id},
    )
    assert response.status_code == 200, response.text
    return response.json()["tokens"]


def bearer(tokens):
    return {"Authorization": f"Bearer {tokens['access_token']}"}


def test_logout_ends_only_the_callers_session(client):
    victim = login(client)
    attacker = login(client)
    assert victim["session_id"] != attacker["session_id"]

    response = client.post(
        "/api/auth/logout", json={"session_id": victim["session_id"]}, headers=bearer(attacker)
    )

    assert response.status_code == 204
    assert client.get("/api/auth/me", headers=bearer(victim)).status_code == 200
    assert client.get("/api/auth/me", headers=bearer(attacker)).status_code == 401


def test_logout_requires_a_valid_token(client):
    victim = login(client)

    response = client.post("/api/auth/logout", json={"session_id": victim["session_id"]})

    assert response.status_code == 401
    assert client.get("/api/auth/me", headers=bearer(victim)).status_code == 200


def test_login_does_not_take_over_another_users_session(make_client):
    from app import app_state

    make_client(**BASIC)
    manager = AuthManager(app_state.config)
    with app_state.db_manager.get_session() as session:
        service = AuthService(session, manager)
        alice = service._get_or_create_user(
            "basic", f"alice-{uuid.uuid4()}@x.test", None, "a", None
        )
        mallory = service._get_or_create_user("basic", f"m-{uuid.uuid4()}@x.test", None, "m", None)
        alice_login = service._create_session_for_user(alice, "basic", ())
        alice_session = alice_login.session.session_id

        mallory_login = service._create_session_for_user(
            mallory, "basic", (), session_id=alice_session
        )

        assert mallory_login.session.session_id != alice_session
        assert service.authenticate_access_token(alice_login.access_token).id == alice.id
        same_user = service._create_session_for_user(alice, "basic", (), session_id=alice_session)
        assert same_user.session.session_id == alice_session
        assert session.query(UserDB).count() >= 2
