"""Alembic migrations build the schema the models expect on a fresh database."""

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


def test_upgrade_head_is_idempotent(migrated_sqlite_url):
    # Every start runs migrations against an existing database.
    result = alembic_upgrade_head(migrated_sqlite_url)
    assert result.returncode == 0, result.stderr
