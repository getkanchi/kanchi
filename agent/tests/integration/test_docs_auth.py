"""API docs need authentication when it is on."""

import base64

import pytest

BASIC = {
    "auth_enabled": True,
    "auth_basic_enabled": True,
    "basic_auth_username": "admin",
    "basic_auth_password": "correct horse",
}


def basic(user, password):
    return {"Authorization": "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()}


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_docs_are_public_without_auth(make_client, path):
    assert make_client().get(path).status_code == 200


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_docs_need_credentials_when_auth_is_on(make_client, path):
    client = make_client(**BASIC)

    anonymous = client.get(path)
    wrong = client.get(path, headers=basic("admin", "nope"))
    right = client.get(path, headers=basic("admin", "correct horse"))

    assert anonymous.status_code == 401
    assert anonymous.headers["www-authenticate"].startswith("Basic")
    assert wrong.status_code == 401
    assert right.status_code == 200


def test_openapi_accepts_a_bearer_token(make_client):
    client = make_client(**BASIC)
    token = client.post(
        "/api/auth/basic/login", json={"username": "admin", "password": "correct horse"}
    ).json()["tokens"]["access_token"]

    response = client.get("/openapi.json", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 200
    assert "/api/health" in response.json()["paths"]


def test_docs_basic_attempts_are_rate_limited(make_client):
    client = make_client(**BASIC)
    for n in range(5):
        client.get("/openapi.json", headers=basic("admin", f"wrong-{n}"))

    assert client.get("/openapi.json", headers=basic("admin", "correct horse")).status_code == 429
