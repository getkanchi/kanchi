"""Fixtures shared by the integration tests."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

AGENT_DIR = Path(__file__).resolve().parents[2]


def alembic_upgrade_head(database_url: str) -> subprocess.CompletedProcess:
    """Run `alembic upgrade head` the way production does: DATABASE_URL in a fresh process.

    It must be a subprocess: config.Config reads DATABASE_URL when the module is first
    imported, and alembic/env.py takes its URL from Config, so an in-process run would
    migrate whatever database the test session imported first (agent/kanchi.db by default).
    """
    env = {**os.environ, "DATABASE_URL": database_url}
    return subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=AGENT_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


@pytest.fixture(scope="module")
def migrated_sqlite_url(tmp_path_factory) -> str:
    """A fresh SQLite file migrated to head; one per test module."""
    path = tmp_path_factory.mktemp("db") / "kanchi.db"
    url = f"sqlite:///{path}"
    result = alembic_upgrade_head(url)
    assert result.returncode == 0, result.stderr
    return url
