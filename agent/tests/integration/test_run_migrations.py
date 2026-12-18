"""DatabaseManager.run_migrations migrates the database it was given, from any directory."""

import os

from sqlalchemy import inspect

from database import Base, DatabaseManager
from tests.integration.conftest import alembic_upgrade_head


def test_run_migrations_uses_its_own_url_from_another_directory(tmp_path, monkeypatch):
    # A "%" in the URL (a percent-encoded password, here a file name) used to crash
    # start-up with a configparser interpolation error, the relative script_location
    # needed agent/ as the working directory, and env.py replaced the URL with
    # DATABASE_URL. The environment points elsewhere to prove the given URL wins.
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'wrong.db'}")
    manager = DatabaseManager(f"sqlite:///{tmp_path / 'odd%25name.db'}")
    try:
        manager.run_migrations()
        tables = set(inspect(manager.engine).get_table_names())
    finally:
        manager.engine.dispose()

    assert set(Base.metadata.tables) - tables == set()
    assert not (tmp_path / "wrong.db").exists()
    assert os.getcwd() == str(tmp_path)


def test_command_line_reads_database_url_with_a_percent(tmp_path):
    result = alembic_upgrade_head(f"sqlite:///{tmp_path / 'cli%25name.db'}")
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "cli%name.db").exists()
