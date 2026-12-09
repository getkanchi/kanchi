"""Start-up migrations hold a database-wide lock, so two processes cannot run them at once.

Here the connection is a fake that records the statements. The locks themselves are
exercised on real servers by tests/integration/test_migrations.py, which starts two
migration runs at once (run it with KANCHI_TEST_DATABASE_URL for PostgreSQL or MySQL).
"""

import fcntl
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

import database
from database import (
    MIGRATION_LOCK_KEY,
    MIGRATION_LOCK_NAME,
    MIGRATION_LOCK_TIMEOUT_SECONDS,
    DatabaseManager,
    migration_lock,
)


class FakeConnection:
    def __init__(self, dialect: str, lock_result=1, database: str | None = None):
        self.dialect = SimpleNamespace(name=dialect)
        self.engine = SimpleNamespace(url=SimpleNamespace(database=database))
        self.lock_result = lock_result
        self.calls: list[tuple] = []
        self._in_transaction = False

    def execute(self, statement):
        compiled = statement.compile()
        self.calls.append(("execute", str(compiled), dict(compiled.params)))
        self._in_transaction = True
        return SimpleNamespace(scalar=lambda: self.lock_result)

    def commit(self):
        self.calls.append(("commit",))
        self._in_transaction = False

    def rollback(self):
        self.calls.append(("rollback",))
        self._in_transaction = False

    def in_transaction(self):
        return self._in_transaction

    def statements(self):
        return [call[1] for call in self.calls if call[0] == "execute"]


def test_postgresql_holds_an_advisory_lock_around_the_body():
    connection = FakeConnection("postgresql")
    with migration_lock(connection):
        connection.calls.append(("body",))

    assert connection.calls == [
        ("execute", "SELECT pg_advisory_lock(:key)", {"key": MIGRATION_LOCK_KEY}),
        ("commit",),
        ("body",),
        ("execute", "SELECT pg_advisory_unlock(:key)", {"key": MIGRATION_LOCK_KEY}),
        ("commit",),
    ]


def test_mysql_holds_a_named_lock_around_the_body():
    connection = FakeConnection("mysql")
    with migration_lock(connection):
        connection.calls.append(("body",))

    assert connection.calls == [
        (
            "execute",
            "SELECT GET_LOCK(:name, :timeout)",
            {"name": MIGRATION_LOCK_NAME, "timeout": MIGRATION_LOCK_TIMEOUT_SECONDS},
        ),
        ("commit",),
        ("body",),
        ("execute", "SELECT RELEASE_LOCK(:name)", {"name": MIGRATION_LOCK_NAME}),
        ("commit",),
    ]


@pytest.mark.parametrize("lock_result", [0, None])
def test_mysql_refuses_to_migrate_without_the_lock(lock_result):
    # GET_LOCK returns 0 on timeout and NULL on error; neither may run the migrations.
    connection = FakeConnection("mysql", lock_result=lock_result)
    body_ran = False
    with pytest.raises(RuntimeError, match="migration lock"):
        with migration_lock(connection):
            body_ran = True

    assert not body_ran
    assert not any("RELEASE_LOCK" in statement for statement in connection.statements())


RELEASE = {
    "postgresql": "SELECT pg_advisory_unlock(:key)",
    "mysql": "SELECT RELEASE_LOCK(:name)",
}


@pytest.mark.parametrize("dialect", ["postgresql", "mysql"])
def test_lock_is_released_when_a_migration_fails(dialect):
    connection = FakeConnection(dialect)
    with pytest.raises(ValueError):
        with migration_lock(connection):
            connection.execute(database.text("SELECT 1"))  # a migration's open transaction
            raise ValueError("migration failed")

    # The failed transaction is rolled back first, then the lock is released.
    assert [call[:2] for call in connection.calls[-3:]] == [
        ("rollback",),
        ("execute", RELEASE[dialect]),
        ("commit",),
    ]


def _lock_is_free(path) -> bool:
    with open(path, "a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        fcntl.flock(handle, fcntl.LOCK_UN)
        return True


def test_sqlite_holds_a_file_lock_beside_the_database(tmp_path):
    # Alembic's DDL commits statement by statement on SQLite, so the database's own locks
    # do not keep a second process out of a migration run; a file lock does.
    database_file = tmp_path / "kanchi.db"
    lock_file = tmp_path / "kanchi.db.migration-lock"
    connection = FakeConnection("sqlite", database=str(database_file))
    with migration_lock(connection):
        held = not _lock_is_free(lock_file)

    assert held
    assert _lock_is_free(lock_file)
    assert connection.calls == []


def test_sqlite_in_memory_takes_no_lock(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    connection = FakeConnection("sqlite", database=":memory:")
    with migration_lock(connection):
        pass

    assert list(tmp_path.iterdir()) == []
    assert connection.calls == []


def test_run_migrations_goes_through_the_lock(tmp_path, monkeypatch):
    # alembic/env.py imports migration_lock from database on every run.
    entered = []
    original = database.migration_lock

    @contextmanager
    def recording_lock(connection):
        entered.append(connection.dialect.name)
        with original(connection):
            yield

    monkeypatch.setattr(database, "migration_lock", recording_lock)
    manager = DatabaseManager(f"sqlite:///{tmp_path / 'kanchi.db'}")
    try:
        manager.run_migrations()
    finally:
        manager.engine.dispose()

    assert entered == ["sqlite"]
