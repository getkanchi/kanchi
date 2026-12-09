"""OAuth admits only verified emails; without an email pattern it warns at start-up."""

import logging
from urllib.parse import parse_qs, urlparse

import pytest

from config import Config
from security.auth import OAUTH_BINDING_COOKIE
from security.exposure import warn_about_oauth_policy
from services.auth_service import AuthService, select_github_primary_email

OAUTH = {
    "auth_enabled": True,
    "auth_google_enabled": True,
    "google_client_id": "client-id",
    "google_client_secret": "client-secret",
    "oauth_redirect_base_url": "http://testserver",
}


def sign_in(client, monkeypatch, userinfo):
    async def fake_exchange(self, provider_cfg, code, redirect_uri):
        return {"access_token": "provider-token"}

    async def fake_userinfo(self, provider_cfg, token_data):
        return dict(userinfo)

    monkeypatch.setattr(AuthService, "_exchange_oauth_code", fake_exchange)
    monkeypatch.setattr(AuthService, "_fetch_userinfo", fake_userinfo)
    authorize = client.get("/api/auth/oauth/google/authorize")
    assert authorize.status_code == 200, authorize.text
    state = parse_qs(urlparse(authorize.json()["authorization_url"]).query)["state"][0]
    client.cookies.set(OAUTH_BINDING_COOKIE, authorize.cookies.get(OAUTH_BINDING_COOKIE))
    return client.get(
        "/api/auth/oauth/google/callback",
        params={"code": "code", "state": state},
        headers={"Accept": "application/json"},
    )


def test_without_email_patterns_any_verified_account_signs_in(make_client, monkeypatch):
    client = make_client(**OAUTH, allowed_email_patterns=[])

    response = sign_in(
        client, monkeypatch, {"sub": "9", "email": "anyone@gmail.test", "email_verified": True}
    )

    assert response.status_code == 200, response.text


@pytest.mark.parametrize("verified", [False, None, "false"])
def test_unverified_google_email_is_refused(make_client, monkeypatch, verified):
    client = make_client(**OAUTH, allowed_email_patterns=["*@corp.test"])
    userinfo = {"sub": "1", "email": "x@corp.test"}
    if verified is not None:
        userinfo["email_verified"] = verified

    response = sign_in(client, monkeypatch, userinfo)

    assert response.status_code == 400
    assert "not verified" in response.text


def test_verified_email_matching_a_pattern_signs_in(make_client, monkeypatch):
    client = make_client(**OAUTH, allowed_email_patterns=["*@corp.test"])

    response = sign_in(
        client, monkeypatch, {"sub": "1", "email": "x@corp.test", "email_verified": True}
    )

    assert response.status_code == 200
    assert response.json()["user"]["email"] == "x@corp.test"


@pytest.mark.parametrize(
    ("emails", "expected"),
    [
        ([{"email": "a@corp.test", "primary": True, "verified": True}], "a@corp.test"),
        ([{"email": "a@corp.test", "primary": True, "verified": False}], None),
        (
            [
                {"email": "a@corp.test", "primary": False, "verified": True},
                {"email": "b@other.test", "primary": True, "verified": False},
            ],
            None,
        ),
        ({"message": "Bad credentials"}, None),
        ([], None),
    ],
)
def test_github_uses_only_a_verified_primary_address(emails, expected):
    assert select_github_primary_email(emails) == expected


def test_github_ignores_unverified_profile_email(monkeypatch):
    import asyncio

    from security.auth import AuthManager

    calls = []

    class FakeResponse:
        def __init__(self, status, body):
            self.status, self._body = status, body

        async def json(self):
            return self._body

        async def text(self):
            return ""

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

    class FakeSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        def get(self, url, headers=None):
            calls.append(url)
            if url.endswith("/user/emails"):
                return FakeResponse(
                    200, [{"email": "attacker@corp.test", "primary": True, "verified": False}]
                )
            return FakeResponse(200, {"id": 5, "login": "x", "email": "attacker@corp.test"})

    import services.auth_service as auth_service_module

    monkeypatch.setattr(auth_service_module.aiohttp, "ClientSession", lambda *a, **k: FakeSession())
    config = Config(auth_enabled=True, auth_github_enabled=True, github_client_id="i")
    manager = AuthManager(config)
    service = AuthService(session=None, auth_manager=manager)

    data = asyncio.run(
        service._fetch_userinfo(manager.get_oauth_provider("github"), {"access_token": "t"})
    )

    assert calls[-1].endswith("/user/emails")
    assert data["email"] is None
    assert service._email_verified(data) is False


@pytest.mark.parametrize(
    ("patterns", "expected"),
    [
        ([], "any Google or GitHub account"),
        (["*@corp.test"], None),
    ],
)
def test_startup_warning_about_oauth_admission(caplog, patterns, expected):
    caplog.set_level(logging.WARNING)

    warn_about_oauth_policy(Config(**OAUTH, allowed_email_patterns=patterns))

    if expected:
        assert expected in caplog.text
    else:
        assert caplog.text == ""


def test_google_authorization_does_not_request_offline_access(make_client):
    client = make_client(**OAUTH, allowed_email_patterns=["*@corp.test"])

    url = client.get("/api/auth/oauth/google/authorize").json()["authorization_url"]
    query = parse_qs(urlparse(url).query)

    assert "access_type" not in query
    assert query.get("prompt") != ["consent"]


def test_email_patterns_do_not_lock_out_the_basic_auth_user(make_client):
    client = make_client(
        **OAUTH,
        auth_basic_enabled=True,
        basic_auth_username="admin",
        basic_auth_password="correct horse",
        allowed_email_patterns=["*@corp.test"],
    )

    signed_in = client.post(
        "/api/auth/basic/login", json={"username": "admin", "password": "correct horse"}
    )
    wrong = client.post("/api/auth/basic/login", json={"username": "admin", "password": "nope"})

    assert signed_in.status_code == 200, signed_in.text
    assert signed_in.json()["user"]["email"] == "admin"
    assert wrong.status_code == 401
