"""The development-only frontend log endpoint writes one line per call."""

import logging

from api.log_routes import single_log_line


def test_newlines_and_control_characters_are_escaped():
    assert (
        single_log_line("a\nFAKE [BACKEND] ERROR\r\x1b[31m")
        == "a\\nFAKE [BACKEND] ERROR\\r\\x1b[31m"
    )
    assert len(single_log_line("x" * 10_000)) < 4100


def test_endpoint_logs_a_single_line(make_client, caplog):
    client = make_client(development_mode=True)
    caplog.set_level(logging.INFO, logger="kanchi.frontend")

    response = client.post(
        "/api/logs/frontend",
        json={"level": "info", "message": "hello\n2026-12-01 [BACKEND] ERROR - forged"},
    )

    assert response.status_code == 200
    records = [r for r in caplog.records if r.name == "kanchi.frontend"]
    assert len(records) == 1
    assert "\n" not in records[0].getMessage()
