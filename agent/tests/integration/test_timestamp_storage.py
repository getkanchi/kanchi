"""Kanchi's PostgreSQL and MySQL sessions run in UTC, whatever the server's own setting.

Runs on SQLite, or on the database KANCHI_TEST_DATABASE_URL names (see conftest.py).
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select, text

from database import AppSettingDB, create_database_engine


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
