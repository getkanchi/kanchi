"""Timestamps keep their microseconds, and sessions run in UTC, on every database.

Runs on SQLite, or on the database KANCHI_TEST_DATABASE_URL names (see conftest.py).
On MySQL a DATETIME without a precision rounded every value to the second; migration
dfbf8a47aa12 widens the columns of an existing database to DATETIME(6).
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import inspect, select, text
from sqlalchemy.dialects import mysql

from database import AppSettingDB, TaskEventDB, create_database_engine


def test_every_timestamp_column_keeps_microseconds(migrated_database_url):
    engine = create_database_engine(migrated_database_url)
    try:
        inspector = inspect(engine)
        dialect = engine.dialect.name
        for table in inspector.get_table_names():
            for column in inspector.get_columns(table):
                column_type = column["type"]
                if dialect in ("mysql", "mariadb") and isinstance(column_type, mysql.DATETIME):
                    assert column_type.fsp == 6, (table, column["name"])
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
