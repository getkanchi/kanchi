"""Alembic migrations build the schema the models expect on a fresh database."""

import importlib.util
import os
import subprocess
import sys

from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect, text

from database import Base
from tests.integration.conftest import AGENT_DIR, alembic_upgrade_head

DROP_REDUNDANT_INDEXES = (
    AGENT_DIR / "alembic" / "versions" / "7e3b9c1d4f20_drop_redundant_indexes.py"
)


def test_upgrade_head_creates_every_model_table(migrated_sqlite_url):
    engine = create_engine(migrated_sqlite_url)
    try:
        tables = set(inspect(engine).get_table_names())
    finally:
        engine.dispose()

    assert "alembic_version" in tables
    assert set(Base.metadata.tables) - tables == set()


def test_models_match_the_migrated_schema(migrated_sqlite_url):
    # Deployed databases are built by the migrations, so the models must describe exactly
    # what they create: tables, columns, types, nullability, server defaults, indexes and
    # constraints. Tests that use create_all() would otherwise run against a schema no
    # deployment has, and the next `alembic revision --autogenerate` would pick up the
    # difference as unrelated changes.
    engine = create_engine(migrated_sqlite_url)
    try:
        with engine.connect() as connection:
            context = MigrationContext.configure(
                connection, opts={"compare_type": True, "compare_server_default": True}
            )
            differences = compare_metadata(context, Base.metadata)
    finally:
        engine.dispose()

    assert differences == []


def test_upgrade_head_is_idempotent(migrated_sqlite_url):
    # Every start runs migrations against an existing database.
    result = alembic_upgrade_head(migrated_sqlite_url)
    assert result.returncode == 0, result.stderr


def _alembic(database_url: str, *args: str) -> None:
    result = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=AGENT_DIR,
        env={**os.environ, "DATABASE_URL": database_url},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def _index_names(database_url: str) -> set[str | None]:
    engine = create_engine(database_url)
    try:
        inspector = inspect(engine)
        return {
            index["name"]
            for table in inspector.get_table_names()
            for index in inspector.get_indexes(table)
        }
    finally:
        engine.dispose()


def test_redundant_indexes_migration_downgrades_and_upgrades(tmp_path):
    spec = importlib.util.spec_from_file_location("drop_redundant", DROP_REDUNDANT_INDEXES)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    redundant = {name for name, _, _ in migration.REDUNDANT_INDEXES}
    url = f"sqlite:///{tmp_path / 'kanchi.db'}"

    _alembic(url, "upgrade", "head")
    assert _index_names(url) & redundant == set()

    _alembic(url, "downgrade", migration.down_revision)
    assert redundant <= _index_names(url)

    # A database that already lacks one of the indexes still upgrades.
    engine = create_engine(url)
    with engine.begin() as connection:
        connection.execute(text("DROP INDEX idx_active_tasks"))
    engine.dispose()
    _alembic(url, "upgrade", "head")
    assert _index_names(url) & redundant == set()
