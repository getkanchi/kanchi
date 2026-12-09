"""Password sign-in is rate limited and never logs the attempted user name."""

import pytest

from security.rate_limit import LoginRateLimiter

BASIC = {
    "auth_enabled": True,
    "auth_basic_enabled": True,
    "basic_auth_username": "admin",
    "basic_auth_password": "correct horse",
}


def attempt(client, password, username="admin"):
    return client.post("/api/auth/basic/login", json={"username": username, "password": password})


def test_repeated_failures_are_refused_with_retry_after(make_client):
    client = make_client(**BASIC)

    statuses = [attempt(client, f"wrong-{n}").status_code for n in range(5)]
    blocked = attempt(client, "correct horse")

    assert statuses == [401] * 5
    assert blocked.status_code == 429
    assert int(blocked.headers["retry-after"]) > 0


def test_failed_login_does_not_log_the_user_name(make_client, caplog):
    caplog.set_level("INFO")
    client = make_client(**BASIC)

    attempt(client, "x", username="hunter2-typed-in-the-wrong-box")

    assert "hunter2" not in caplog.text


def test_limiter_counts_per_user_and_per_address_and_expires():
    now = [0.0]
    limiter = LoginRateLimiter(
        max_failures_per_user=2, max_failures_per_address=3, window_seconds=60, clock=lambda: now[0]
    )

    limiter.record_failure("1.1.1.1", "alice")
    limiter.record_failure("1.1.1.1", "alice")
    assert limiter.retry_after("1.1.1.1", "alice") == 60
    assert limiter.retry_after("1.1.1.1", "bob") is None
    assert limiter.retry_after("2.2.2.2", "alice") is None

    limiter.record_failure("1.1.1.1", "bob")
    assert limiter.retry_after("1.1.1.1", "carol") == 60  # address limit reached

    now[0] = 61
    assert limiter.retry_after("1.1.1.1", "alice") is None


def test_success_clears_the_user_count():
    limiter = LoginRateLimiter(max_failures_per_user=2)
    limiter.record_failure("1.1.1.1", "alice")
    limiter.record_success("1.1.1.1", "alice")
    limiter.record_failure("1.1.1.1", "alice")

    assert limiter.retry_after("1.1.1.1", "alice") is None


@pytest.mark.parametrize("keys", [5])
def test_memory_is_bounded(keys):
    limiter = LoginRateLimiter(max_keys=keys)
    for n in range(100):
        limiter.record_failure(f"10.0.0.{n}", "x")

    assert len(limiter._failures) <= keys


def test_failures_through_an_untrusted_proxy_do_not_lock_everyone_out(
    make_client, caplog, monkeypatch
):
    # Behind an ingress Uvicorn does not trust, every client has the proxy's address: 20
    # failures from anyone used to lock every user out for five minutes.
    import security.rate_limit

    monkeypatch.setattr(security.rate_limit, "_warned_proxies", set())
    client = make_client(**BASIC)
    with caplog.at_level("WARNING", logger="security.rate_limit"):
        for n in range(24):
            response = client.post(
                "/api/auth/basic/login",
                json={"username": f"guess-{n % 6}", "password": "nope"},
                headers={"X-Forwarded-For": f"198.51.100.{n}"},
            )
            assert response.status_code == 401
    response = client.post(
        "/api/auth/basic/login",
        json={"username": "admin", "password": "correct horse"},
        headers={"X-Forwarded-For": "203.0.113.9"},
    )
    assert response.status_code == 200
    warnings = [r.getMessage() for r in caplog.records if r.name == "security.rate_limit"]
    assert len(warnings) == 1
    assert "FORWARDED_ALLOW_IPS=testclient" in warnings[0]


def test_the_per_user_limit_still_holds_through_an_untrusted_proxy(make_client):
    client = make_client(**BASIC)
    for n in range(5):
        response = client.post(
            "/api/auth/basic/login",
            json={"username": "admin", "password": f"wrong-{n}"},
            headers={"X-Forwarded-For": f"198.51.100.{n}"},
        )
        assert response.status_code == 401
    blocked = attempt(client, "correct horse")
    assert blocked.status_code == 429


def test_a_user_name_is_protected_from_many_addresses():
    limiter = LoginRateLimiter(
        max_failures_per_user=5, max_failures_per_username=10, window_seconds=60
    )
    for n in range(10):
        assert limiter.retry_after(f"10.0.0.{n}", "admin") is None
        limiter.record_failure(f"10.0.0.{n}", "admin")
    assert limiter.retry_after("10.9.9.9", "admin") == 60
    assert limiter.retry_after("10.9.9.9", "someone-else") is None


def test_a_shared_address_skips_only_the_per_address_limit():
    limiter = LoginRateLimiter(max_failures_per_address=3, window_seconds=60)
    for name in ("a", "b", "c"):
        limiter.record_failure("10.0.0.1", name, shared_address=True)
    assert limiter.retry_after("10.0.0.1", "d", shared_address=True) is None
    for name in ("a", "b", "c"):
        limiter.record_failure("10.0.0.2", name)
    assert limiter.retry_after("10.0.0.2", "d") == 60


class _Request:
    def __init__(self, host, forwarded=()):
        from starlette.datastructures import Headers

        self.client = type("Client", (), {"host": host})()
        self.headers = Headers(raw=[(b"x-forwarded-for", value.encode()) for value in forwarded])


def test_which_addresses_are_shared():
    from security.rate_limit import sign_in_address

    assert sign_in_address(_Request("198.51.100.7")) == ("198.51.100.7", False)
    # Uvicorn trusted the proxy and put the client's address in place.
    assert sign_in_address(_Request("198.51.100.7", ["198.51.100.7, 10.0.0.2"])) == (
        "198.51.100.7",
        False,
    )
    # Not trusted: the address is the proxy's.
    assert sign_in_address(_Request("10.0.0.2", ["198.51.100.7"])) == ("10.0.0.2", True)


def test_trusted_proxies_reach_uvicorn(monkeypatch):
    import app as app_module
    from config import Config

    monkeypatch.setenv("FORWARDED_ALLOW_IPS", "10.0.0.0/8")
    assert Config().forwarded_allow_ips == "10.0.0.0/8"
    calls = {}
    monkeypatch.setattr(app_module.uvicorn, "run", lambda app, **kwargs: calls.update(kwargs))
    monkeypatch.setattr(app_module, "create_app", lambda: object())
    app_module.start_server()
    assert calls["proxy_headers"] is True
    assert calls["forwarded_allow_ips"] == "10.0.0.0/8"
