"""Alembic migrations build the schema the models expect on a fresh database."""

from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect

from database import Base
from tests.integration.conftest import alembic_upgrade_head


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
