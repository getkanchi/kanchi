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


@pytest.mark.parametrize("host", ["0.0.0.0", "::", "[::]"])
def test_every_interface_warns_and_says_reachability_depends_on_publishing(caplog, host):
    caplog.set_level(logging.WARNING)

    enforce_exposure_policy(Config(auth_enabled=False, ws_host=host, ws_port=8765))

    records = [r for r in caplog.records if "Authentication is OFF" in r.getMessage()]
    assert len(records) == 1 and records[0].levelno == logging.WARNING
    text = caplog.text
    assert "listens on every network interface" in text
    assert "depends on how the port is" in text and "published" in text
    assert "rerun any task" in text
    assert "AUTH_ENABLED=true" in text
    assert "publish the port on 127.0.0.1 only" in text


def test_a_specific_address_warns_without_the_container_hedge(caplog):
    caplog.set_level(logging.WARNING)

    enforce_exposure_policy(Config(auth_enabled=False, ws_host="10.0.0.5", ws_port=8765))

    text = caplog.text
    assert "Kanchi listens on 10.0.0.5:8765." in text
    assert "Anyone who can reach this address" in text
    assert "every network interface" not in text
    assert "rerun any task" in text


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
