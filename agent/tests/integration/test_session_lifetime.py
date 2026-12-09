"""Refreshing cannot keep a session alive past SESSION_MAX_LIFETIME_HOURS."""

from datetime import UTC, datetime, timedelta

import security.auth as auth_module

BASIC = {
    "auth_enabled": True,
    "auth_basic_enabled": True,
    "basic_auth_username": "admin",
    "basic_auth_password": "correct horse",
    "session_max_lifetime_hours": 48,
    "refresh_token_lifetime_hours": 24,
}


class Clock:
    """Shifts every datetime.now() that security.auth and services.auth_service see."""

    offset = timedelta()

    @classmethod
    def install(cls, monkeypatch):
        import api.auth_routes as routes_module
        import security.tokens as tokens_module
        import services.auth_service as service_module

        class ShiftedDatetime(datetime):
            @classmethod
            def now(cls_, tz=None):
                return datetime.now(tz) + cls.offset

        for module in (auth_module, tokens_module, service_module, routes_module):
            monkeypatch.setattr(module, "datetime", ShiftedDatetime)


def refresh(client, tokens):
    return client.post("/api/auth/refresh", json={"refresh_token": tokens["refresh_token"]})


def test_refresh_stops_at_the_absolute_limit(make_client, monkeypatch):
    Clock.offset = timedelta()
    Clock.install(monkeypatch)
    client = make_client(**BASIC)
    tokens = client.post(
        "/api/auth/basic/login", json={"username": "admin", "password": "correct horse"}
    ).json()["tokens"]

    for hours in (20, 40):  # each refresh happens before the refresh token expires
        Clock.offset = timedelta(hours=hours)
        response = refresh(client, tokens)
        assert response.status_code == 200, response.text
        tokens = response.json()["tokens"]

    # The token from the 40 h refresh may live only until 48 h after sign-in, not 64 h.
    assert tokens["refresh_expires_in"] <= 8 * 3600 + 5

    Clock.offset = timedelta(hours=47, minutes=59)
    last = refresh(client, tokens)
    assert last.status_code == 200
    Clock.offset = timedelta(hours=48, minutes=1)
    expired = refresh(client, last.json()["tokens"])
    assert expired.status_code == 401


def test_refresh_token_carries_the_sign_in_time(make_client):
    from app import app_state

    make_client(**BASIC)
    manager = auth_module.AuthManager(app_state.config)
    signed_in = datetime.now(UTC) - timedelta(hours=1)
    token, expires = manager.create_refresh_token("u", "s", signed_in_at=signed_in)

    payload = manager.decode_refresh_token(token)
    assert abs((manager.signed_in_at(payload) - signed_in).total_seconds()) < 1
    assert expires <= signed_in + timedelta(hours=48)


def test_expired_refresh_token_is_a_401_not_a_500(make_client):
    from app import app_state

    client = make_client(**BASIC)
    manager = auth_module.AuthManager(app_state.config)
    token, _ = manager.token_manager.create_token(
        token_type="refresh", user_id="u", session_id="s", expires_in=timedelta(seconds=-5)
    )

    assert client.post("/api/auth/refresh", json={"refresh_token": token}).status_code == 401
