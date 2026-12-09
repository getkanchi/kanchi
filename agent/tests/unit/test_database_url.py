"""DATABASE_URL: an unsupported form stops Kanchi with one line naming the supported ones."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from database import SUPPORTED_DATABASE_FORMS, UnsupportedDatabaseURL, check_database_url

AGENT_DIR = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(
    "url",
    [
        "sqlite:///kanchi.db",
        "sqlite:////data/kanchi.db",
        "postgresql://u:p@db/kanchi",
        "postgresql+psycopg2://u:p@db/kanchi",
        "postgresql+psycopg://u:p@db/kanchi",
        "mysql+pymysql://u:p@db/kanchi",
        "mariadb+pymysql://u:p@db/kanchi",
    ],
)
def test_supported_urls_pass(url):
    check_database_url(url)


@pytest.mark.parametrize(
    ("url", "hint"),
    [
        ("mysql://u:p@db/kanchi", "mysql+pymysql://"),
        ("mysql+aiomysql://u:p@db/kanchi", "mysql+pymysql://"),
        ("mysql+mysqldb://u:p@db/kanchi", "mysql+pymysql://"),
        ("postgres://u:p@db/kanchi", "postgresql://"),
        ("postgresql+asyncpg://u:p@db/kanchi", "postgresql+psycopg://"),
        ("oracle://u:p@db/kanchi", "sqlite:///path"),
    ],
)
def test_other_urls_are_refused_naming_the_supported_forms(url, hint):
    with pytest.raises(UnsupportedDatabaseURL) as caught:
        check_database_url(url)
    message = str(caught.value)
    assert SUPPORTED_DATABASE_FORMS in message
    assert hint in message
    assert "\n" not in message
    assert "p@db" not in message  # never the credentials


def test_an_installed_synchronous_driver_keeps_working(monkeypatch):
    """Someone who installed mysqlclient for mysql:// before is not locked out."""
    import types

    monkeypatch.setitem(sys.modules, "MySQLdb", types.ModuleType("MySQLdb"))
    check_database_url("mysql://u:p@db/kanchi")


def test_an_async_driver_is_refused_even_when_installed(monkeypatch):
    import types

    monkeypatch.setitem(sys.modules, "aiomysql", types.ModuleType("aiomysql"))
    with pytest.raises(UnsupportedDatabaseURL, match="an async driver"):
        check_database_url("mysql+aiomysql://u:p@db/kanchi")


def test_not_a_url_is_refused():
    with pytest.raises(UnsupportedDatabaseURL, match="not a database URL"):
        check_database_url("kanchi.db")


def test_python_app_py_stops_with_one_line(tmp_path):
    env = {
        **os.environ,
        "DATABASE_URL": "mysql+aiomysql://root:secret@127.0.0.1:1/kanchi",
        "WS_HOST": "127.0.0.1",
        "WS_PORT": "1",
        "FRONTEND_DIST_DIR": str(tmp_path / "no-ui"),
    }
    result = subprocess.run(
        [sys.executable, "app.py"],
        cwd=AGENT_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )

    assert result.returncode == 1
    lines = [line for line in result.stderr.splitlines() if "Kanchi cannot start" in line]
    assert lines == [
        "Kanchi cannot start: DATABASE_URL uses mysql+aiomysql://, an async driver, which "
        f"Kanchi cannot use. Use {SUPPORTED_DATABASE_FORMS}. For MySQL write mysql+pymysql:// "
        "instead."
    ]
    assert "Traceback" not in result.stderr
    assert "secret" not in result.stderr
