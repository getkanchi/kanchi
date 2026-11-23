"""Alembic migrations build the schema the models expect on a fresh database.

Runs on SQLite, or on the database KANCHI_TEST_DATABASE_URL names (see conftest.py).
"""

import importlib.util
import os
import subprocess
import sys

from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import inspect, text

from database import Base, compare_server_default, create_database_engine
from tests.integration.conftest import (
    AGENT_DIR,
    alembic,
    alembic_upgrade_head,
    fresh_database_url,
)

DROP_REDUNDANT_INDEXES = (
    AGENT_DIR / "alembic" / "versions" / "7e3b9c1d4f20_drop_redundant_indexes.py"
)


def test_upgrade_head_creates_every_model_table(migrated_database_url):
    engine = create_database_engine(migrated_database_url)
    try:
        tables = set(inspect(engine).get_table_names())
    finally:
        engine.dispose()

    assert "alembic_version" in tables
    assert set(Base.metadata.tables) - tables == set()


def test_models_match_the_migrated_schema(migrated_database_url):
    # Deployed databases are built by the migrations, so the models must describe exactly
    # what they create: tables, columns, types, nullability, server defaults, indexes and
    # constraints. Tests that use create_all() would otherwise run against a schema no
    # deployment has, and the next `alembic revision --autogenerate` would pick up the
    # difference as unrelated changes.
    engine = create_database_engine(migrated_database_url)
    try:
        with engine.connect() as connection:
            context = MigrationContext.configure(
                connection,
                opts={"compare_type": True, "compare_server_default": compare_server_default},
            )
            differences = compare_metadata(context, Base.metadata)
    finally:
        engine.dispose()

    assert differences == []


def test_upgrade_head_is_idempotent(migrated_database_url):
    # Every start runs migrations against an existing database.
    result = alembic_upgrade_head(migrated_database_url)
    assert result.returncode == 0, result.stderr


def _alembic(database_url: str, *args: str) -> None:
    result = alembic(database_url, *args)
    assert result.returncode == 0, result.stderr


def _index_names(database_url: str) -> set[str | None]:
    engine = create_database_engine(database_url)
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
    url = fresh_database_url(tmp_path)

    _alembic(url, "upgrade", "head")
    assert _index_names(url) & redundant == set()

    _alembic(url, "downgrade", migration.down_revision)
    assert redundant <= _index_names(url)

    # A database that already lacks one of the indexes still upgrades.
    engine = create_database_engine(url)
    on_table = " ON task_events" if engine.dialect.name in ("mysql", "mariadb") else ""
    with engine.begin() as connection:
        connection.execute(text(f"DROP INDEX idx_active_tasks{on_table}"))
    engine.dispose()
    _alembic(url, "upgrade", "head")
    assert _index_names(url) & redundant == set()


def test_concurrent_upgrades_both_reach_head(tmp_path):
    # Replicas, or a rolling deploy, start several Kanchi processes at once, and each runs
    # the migrations. The migration lock makes the second wait for the first; without it
    # both would create the same tables and one would fail.
    url = fresh_database_url(tmp_path)
    env = {**os.environ, "DATABASE_URL": url}
    runs = [
        subprocess.Popen(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            cwd=AGENT_DIR,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for _ in range(2)
    ]
    outcomes = [(run.wait(timeout=300), run.communicate()[1]) for run in runs]

    assert [code for code, _ in outcomes] == [0, 0], [err for _, err in outcomes]
    engine = create_database_engine(url)
    try:
        with engine.connect() as connection:
            versions = connection.execute(text("SELECT version_num FROM alembic_version")).all()
        tables = set(inspect(engine).get_table_names())
    finally:
        engine.dispose()
    assert len(versions) == 1
    assert set(Base.metadata.tables) - tables == set()
