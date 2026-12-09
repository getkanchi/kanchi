import logging

import pytest

from config import Config
from security.exposure import enforce_exposure_policy, is_loopback_host


@pytest.mark.parametrize(
    ("host", "expected"),
    [
        ("127.0.0.1", True),
        ("localhost", True),
        ("::1", True),
        ("[::1]", True),
        ("127.0.0.53", True),
        ("0.0.0.0", False),
        ("::", False),
        ("10.0.0.5", False),
        ("kanchi.internal", False),
    ],
)
def test_loopback_detection(host, expected):
    assert is_loopback_host(host) is expected


def test_warns_when_unauthenticated_on_a_public_address(caplog):
    caplog.set_level(logging.WARNING)

    enforce_exposure_policy(Config(auth_enabled=False, ws_host="0.0.0.0", ws_port=8765))

    assert "Authentication is OFF" in caplog.text
    assert "rerun any task" in caplog.text
    assert "AUTH_ENABLED=true" in caplog.text


@pytest.mark.parametrize(
    "config",
    [
        Config(auth_enabled=False, ws_host="127.0.0.1"),
        Config(auth_enabled=True, ws_host="0.0.0.0"),
    ],
)
def test_no_warning_on_loopback_or_with_auth(caplog, config):
    caplog.set_level(logging.WARNING)

    enforce_exposure_policy(config)

    assert "Authentication is OFF" not in caplog.text


@pytest.mark.parametrize("value", ["", "change-me"])
def test_empty_or_sample_secret_becomes_random(value):
    config = Config(session_secret_key=value, token_secret_key=value)

    assert len(config.session_secret_key) >= 32
    assert config.token_secret_key == config.session_secret_key
