"""The OAuth callback page must not run or show attacker-supplied text."""

import re
from urllib.parse import parse_qs, urlparse

import pytest

from security.auth import OAUTH_BINDING_COOKIE

HOSTILE = "</script><script>alert(document.domain)</script>"


@pytest.fixture
def client(make_client):
    return make_client(
        auth_enabled=True,
        auth_google_enabled=True,
        google_client_id="client-id",
        google_client_secret="client-secret",
        oauth_redirect_base_url="http://testserver",
    )


def executable_scripts(html: str) -> list[str]:
    return re.findall(r"<script>(.*?)</script>", html, flags=re.S)


def test_error_parameter_is_never_echoed(client):
    response = client.get("/api/auth/oauth/google/callback", params={"error": HOSTILE})

    assert response.status_code == 400
    assert "alert" not in response.text
    assert "</script><script>" not in response.text
    assert "Sign-in failed at the provider." in response.text
    # One data block and one fixed script; nothing else can execute.
    assert response.text.count("<script") == 2


def test_known_provider_error_maps_to_fixed_message(client):
    response = client.get("/api/auth/oauth/google/callback", params={"error": "access_denied"})

    assert "Sign-in was cancelled or denied at the provider." in response.text


def test_unknown_provider_in_path_is_not_reflected(client):
    response = client.get(
        "/api/auth/oauth/" + "x<img src=x onerror=alert(1)>" + "/callback",
        params={"code": "c", "state": "s"},
    )

    assert "onerror" not in response.text
    assert "Sign-in failed" in response.text or "Invalid OAuth state token" in response.text


def test_callback_page_has_strict_policy_matching_its_only_script(client):
    import base64
    import hashlib

    response = client.get("/api/auth/oauth/google/callback", params={"error": "access_denied"})
    csp = response.headers["content-security-policy"]
    scripts = executable_scripts(response.text)

    assert len(scripts) == 1
    digest = base64.b64encode(hashlib.sha256(scripts[0].encode()).digest()).decode()
    assert f"script-src 'sha256-{digest}'" in csp
    assert "default-src 'none'" in csp
    assert "frame-ancestors 'none'" in csp
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["referrer-policy"] == "no-referrer"


def test_error_is_logged_without_the_raw_value(client, caplog):
    caplog.set_level("WARNING")
    client.get("/api/auth/oauth/google/callback", params={"error": "bad\nFAKE LOG LINE"})

    assert "FAKE LOG LINE" not in caplog.text


def test_state_is_bound_to_the_browser_that_started_the_flow(client, monkeypatch):
    from services.auth_service import AuthService

    async def fake_exchange(self, provider_cfg, code, redirect_uri):
        return {"access_token": "provider-token"}

    async def fake_userinfo(self, provider_cfg, token_data):
        return {"sub": "1", "email": "attacker@example.test", "email_verified": True}

    monkeypatch.setattr(AuthService, "_exchange_oauth_code", fake_exchange)
    monkeypatch.setattr(AuthService, "_fetch_userinfo", fake_userinfo)

    authorize = client.get("/api/auth/oauth/google/authorize")
    assert authorize.status_code == 200
    state = parse_qs(urlparse(authorize.json()["authorization_url"]).query)["state"][0]
    binding = authorize.cookies.get(OAUTH_BINDING_COOKIE)
    assert binding
    set_cookie = authorize.headers["set-cookie"].lower()
    assert "httponly" in set_cookie and "samesite=lax" in set_cookie

    # A victim's browser does not hold the attacker's binding cookie.
    client.cookies.clear()
    forced = client.get(
        "/api/auth/oauth/google/callback",
        params={"code": "attacker-code", "state": state},
        headers={"Accept": "application/json"},
    )
    assert forced.status_code == 400
    assert "attacker@example.test" not in forced.text

    # The browser that started the flow completes it.
    client.cookies.set(OAUTH_BINDING_COOKIE, binding)
    completed = client.get(
        "/api/auth/oauth/google/callback",
        params={"code": "code", "state": state},
        headers={"Accept": "application/json"},
    )
    assert completed.status_code == 200, completed.text
    assert completed.json()["user"]["email"] == "attacker@example.test"


def test_provider_supplied_name_is_inert_in_the_success_page(client, monkeypatch):
    from services.auth_service import AuthService

    async def fake_exchange(self, provider_cfg, code, redirect_uri):
        return {"access_token": "provider-token"}

    async def fake_userinfo(self, provider_cfg, token_data):
        return {
            "sub": "2",
            "email": "name@example.test",
            "email_verified": True,
            "name": HOSTILE + "\u2028&lt;",
        }

    monkeypatch.setattr(AuthService, "_exchange_oauth_code", fake_exchange)
    monkeypatch.setattr(AuthService, "_fetch_userinfo", fake_userinfo)

    authorize = client.get("/api/auth/oauth/google/authorize")
    state = parse_qs(urlparse(authorize.json()["authorization_url"]).query)["state"][0]
    response = client.get(
        "/api/auth/oauth/google/callback", params={"code": "code", "state": state}
    )

    assert response.status_code == 200
    assert response.text.count("</script>") == 2
    assert "<script><script>" not in response.text
    assert "alert" in response.text  # present, but only as escaped JSON data
    assert "\\u003c/script\\u003e" in response.text
    assert "\u2028" not in response.text
    assert "&lt;" not in response.text
