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


@pytest.fixture
def make_client(monkeypatch, tmp_path, migrated_sqlite_url):
    """Build a TestClient for create_app() with explicit Config values.

    Explicit values keep the developer's environment (AUTH_ENABLED, ALLOWED_HOSTS, ...)
    out of the test: Config freezes most environment values at import. With auth on, the
    auth manager and dependencies the lifespan would build are put on app_state.
    """
    from fastapi.testclient import TestClient

    import app as app_module
    from config import Config
    from database import DatabaseManager
    from security.auth import AuthManager
    from security.dependencies import build_auth_dependencies

    managers = []

    def factory(base_url: str = "http://testserver", **overrides):
        values = {
            "database_url": migrated_sqlite_url,
            "auth_enabled": False,
            "allowed_hosts": [],
            "allowed_origins": [],
            "frontend_dist_dir": str(tmp_path / "no-ui"),
            "session_secret_key": "test-session-secret",
            "token_secret_key": "test-token-secret",
        }
        values.update(overrides)
        config = Config(**values)
        db_manager = DatabaseManager(config.database_url)
        managers.append(db_manager)

        class FixedConfig:
            @staticmethod
            def from_env():
                return config

        monkeypatch.setattr(app_module, "Config", FixedConfig)
        monkeypatch.setattr(app_module.app_state, "config", config)
        monkeypatch.setattr(app_module.app_state, "db_manager", db_manager)
        auth_manager = AuthManager(config)
        monkeypatch.setattr(app_module.app_state, "auth_manager", auth_manager)
        monkeypatch.setattr(
            app_module.app_state,
            "auth_dependencies",
            build_auth_dependencies(config, db_manager, auth_manager),
        )
        return TestClient(app_module.create_app(), base_url=base_url)

    yield factory

    for manager in managers:
        manager.engine.dispose()
