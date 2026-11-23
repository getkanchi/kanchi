"""Fixtures shared by the integration tests.

The tests that need a migrated database get a fresh SQLite file, or, when
KANCHI_TEST_DATABASE_URL names a PostgreSQL or MySQL database, that database emptied
first. That database must be a scratch one: every module drops all of its tables.
"""

import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

AGENT_DIR = Path(__file__).resolve().parents[2]

# A PostgreSQL or MySQL URL runs the database-facing integration tests on that server.
TEST_DATABASE_URL = os.environ.get("KANCHI_TEST_DATABASE_URL", "")
EXTERNAL_DATABASE = bool(TEST_DATABASE_URL) and not TEST_DATABASE_URL.startswith("sqlite")


def empty_database(database_url: str) -> None:
    """Drop every table, alembic_version included, so the migrations start from nothing."""
    from sqlalchemy import MetaData

    from database import create_database_engine

    engine = create_database_engine(database_url)
    try:
        metadata = MetaData()
        metadata.reflect(engine)
        metadata.drop_all(engine)
    finally:
        engine.dispose()


def fresh_database_url(directory: Path) -> str:
    """An empty database: the external test database emptied, else a new SQLite file."""
    if EXTERNAL_DATABASE:
        empty_database(TEST_DATABASE_URL)
        return TEST_DATABASE_URL
    return f"sqlite:///{directory / 'kanchi.db'}"


def alembic(database_url: str, *args: str) -> subprocess.CompletedProcess:
    """Run an alembic command the way production does: DATABASE_URL in a fresh process.

    It must be a subprocess: config.Config reads DATABASE_URL when the module is first
    imported, and alembic/env.py takes its URL from Config, so an in-process run would
    migrate whatever database the test session imported first (agent/kanchi.db by default).
    """
    env = {**os.environ, "DATABASE_URL": database_url}
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=AGENT_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )


def alembic_upgrade_head(database_url: str) -> subprocess.CompletedProcess:
    """Run `alembic upgrade head` in a fresh process (see alembic())."""
    return alembic(database_url, "upgrade", "head")


@pytest.fixture(scope="module")
def migrated_database_url(tmp_path_factory) -> Iterator[str]:
    """A fresh database migrated to head; one per test module."""
    url = fresh_database_url(tmp_path_factory.mktemp("db"))
    result = alembic_upgrade_head(url)
    assert result.returncode == 0, result.stderr
    yield url
    if EXTERNAL_DATABASE:
        empty_database(url)


@pytest.fixture(scope="module")
def migrated_sqlite_url(migrated_database_url: str) -> str:
    """The older name of migrated_database_url; it is PostgreSQL or MySQL when asked for."""
    return migrated_database_url


@pytest.fixture
def make_client(monkeypatch, tmp_path, migrated_database_url):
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
            "database_url": migrated_database_url,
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
