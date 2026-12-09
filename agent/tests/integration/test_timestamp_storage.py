"""Timestamps keep their instant and their microseconds, and sessions run in UTC.

Runs on SQLite, or on the database KANCHI_TEST_DATABASE_URL names (see conftest.py).
On MySQL a DATETIME without a precision rounded every value to the second; on
PostgreSQL five columns had no time zone, so the session's time zone decided what an
aware value became. Migrations dfbf8a47aa12 (MySQL) and 2f2c708b40e6 (PostgreSQL) fix
existing databases.
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import DateTime, bindparam, create_engine, inspect, select, text
from sqlalchemy.dialects import mysql

from database import (
    AppSettingDB,
    RetryRelationshipDB,
    TaskEventDB,
    WorkerEventDB,
    create_database_engine,
)
from tests.integration.conftest import alembic, fresh_database_url

BEFORE_TIMESTAMP_MIGRATIONS = "7e3b9c1d4f20"
STORED = datetime(2024, 1, 1, 12, 0, 17, tzinfo=UTC)
# A session time zone far from UTC, with a half-hour offset to catch any rounding.
OTHER_TIME_ZONE = {
    "postgresql": "SET TIME ZONE 'Asia/Kolkata'",
    "mysql": "SET time_zone = '+05:30'",
}


def _migrate(url: str, revision: str) -> None:
    result = alembic(url, "upgrade", revision)
    assert result.returncode == 0, result.stderr


def _read_in_other_time_zone(url: str, column):
    """Read one value with a plain engine whose session is not in UTC."""
    engine = create_engine(url)
    try:
        with engine.connect() as connection:
            statement = OTHER_TIME_ZONE.get(engine.dialect.name)
            if statement:
                connection.execute(text(statement))
            return connection.execute(select(column)).scalar_one()
    finally:
        engine.dispose()


def test_upgrade_gives_each_stored_value_the_instant_it_was_written_for(tmp_path):
    url = fresh_database_url(tmp_path)
    _migrate(url, BEFORE_TIMESTAMP_MIGRATIONS)

    # Rows as the released version wrote them: aware UTC datetimes, through a session in
    # the server's default time zone. PostgreSQL stored them in the five columns without
    # a time zone as wall-clock time in that zone (13:00:17 for 12:00:17 UTC in Vienna).
    engine = create_engine(url)
    with engine.begin() as connection:
        for statement in (
            "INSERT INTO task_events (task_id, event_type, timestamp, orphaned_at) "
            "VALUES ('t1', 'task-received', :ts, :ts)",
            "INSERT INTO worker_events (hostname, event_type, timestamp) "
            "VALUES ('w1', 'worker-online', :ts)",
            "INSERT INTO retry_relationships (task_id, original_id, created_at, updated_at) "
            "VALUES ('t1', 't1', :ts, :ts)",
        ):
            connection.execute(
                text(statement).bindparams(bindparam("ts", type_=DateTime(timezone=True))),
                {"ts": STORED},
            )
    engine.dispose()

    _migrate(url, "head")

    for column in (
        TaskEventDB.timestamp,
        TaskEventDB.orphaned_at,
        WorkerEventDB.timestamp,
        RetryRelationshipDB.created_at,
        RetryRelationshipDB.updated_at,
    ):
        assert _read_in_other_time_zone(url, column) == STORED, column

    # Downgrading past both migrations and upgrading again keeps the instants too.
    result = alembic(url, "downgrade", BEFORE_TIMESTAMP_MIGRATIONS)
    assert result.returncode == 0, result.stderr
    _migrate(url, "head")
    assert _read_in_other_time_zone(url, TaskEventDB.timestamp) == STORED


def test_every_timestamp_column_keeps_microseconds_and_a_time_zone(migrated_database_url):
    engine = create_database_engine(migrated_database_url)
    try:
        inspector = inspect(engine)
        dialect = engine.dialect.name
        for table in inspector.get_table_names():
            for column in inspector.get_columns(table):
                column_type = column["type"]
                if dialect in ("mysql", "mariadb") and isinstance(column_type, mysql.DATETIME):
                    assert column_type.fsp == 6, (table, column["name"])
                if dialect == "postgresql" and column_type.__class__.__name__ == "TIMESTAMP":
                    assert column_type.timezone, (table, column["name"])
    finally:
        engine.dispose()


def test_events_within_one_second_keep_their_order(migrated_database_url):
    first = datetime(2024, 1, 1, 12, 0, 17, 968_000, tzinfo=UTC)
    second = first + timedelta(milliseconds=20)
    engine = create_database_engine(migrated_database_url)
    try:
        with engine.begin() as connection:
            connection.execute(
                TaskEventDB.__table__.insert(),
                [
                    {"task_id": "order-2", "event_type": "task-succeeded", "timestamp": second},
                    {"task_id": "order-1", "event_type": "task-started", "timestamp": first},
                ],
            )
        with engine.connect() as connection:
            rows = connection.execute(
                select(TaskEventDB.task_id, TaskEventDB.timestamp)
                .where(TaskEventDB.task_id.in_(["order-1", "order-2"]))
                .order_by(TaskEventDB.timestamp)
            ).all()
    finally:
        engine.dispose()

    assert rows == [("order-1", first), ("order-2", second)]


def test_server_default_timestamp_is_utc(migrated_database_url):
    # app_settings.created_at defaults to CURRENT_TIMESTAMP, which MySQL evaluates in the
    # session's time zone and stores without one; Kanchi reads it back as UTC.
    engine = create_database_engine(migrated_database_url)
    try:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO app_settings ("
                    + engine.dialect.identifier_preparer.quote("key")
                    + ", value) VALUES ('tz-check', '1')"
                )
            )
        with engine.connect() as connection:
            created_at = connection.execute(
                select(AppSettingDB.created_at).where(AppSettingDB.key == "tz-check")
            ).scalar_one()
    finally:
        engine.dispose()

    assert abs(created_at - datetime.now(UTC)) < timedelta(minutes=1)


def test_sessions_run_in_utc(migrated_database_url):
    engine = create_database_engine(migrated_database_url)
    try:
        with engine.connect() as connection:
            if engine.dialect.name == "postgresql":
                assert connection.execute(text("SHOW TIME ZONE")).scalar_one() == "UTC"
            elif engine.dialect.name in ("mysql", "mariadb"):
                zone = connection.execute(text("SELECT @@session.time_zone")).scalar_one()
                assert zone == "+00:00"
    finally:
        engine.dispose()
