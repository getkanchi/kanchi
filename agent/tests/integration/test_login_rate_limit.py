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
