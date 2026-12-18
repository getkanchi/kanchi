"""Identifiers compare exactly on every database; text for people stays case-insensitive.

Runs on SQLite, or on the database KANCHI_TEST_DATABASE_URL names (see conftest.py).
MySQL's default collation compared task names, ids, hosts and queues without regard to
case or accents; migration dfbf8a47aa12 gives those columns a binary collation there.
Alembic's drift check does not notice a collation that only the models declare (it
compares collations only when both sides name one), so these tests read them directly.
"""

import pytest
from sqlalchemy import text

from database import Base, TaskEventDB, TaskRegistryDB, create_database_engine
from tests.integration.conftest import alembic, fresh_database_url

BEFORE = "7e3b9c1d4f20"
MYSQL = ("mysql", "mariadb")


def _migrate(url: str, *args: str):
    result = alembic(url, *args)
    assert result.returncode == 0, result.stderr
    return result


def _collations(engine) -> dict[tuple[str, str], str | None]:
    with engine.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT TABLE_NAME, COLUMN_NAME, COLLATION_NAME FROM information_schema.COLUMNS "
                "WHERE TABLE_SCHEMA = DATABASE()"
            )
        )
        return {(table, column): collation for table, column, collation in rows}


def _table_collations(engine) -> dict[str, str]:
    with engine.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT TABLE_NAME, TABLE_COLLATION FROM information_schema.TABLES "
                "WHERE TABLE_SCHEMA = DATABASE()"
            )
        )
        return dict(rows.all())


def _declared_collation(column, dialect) -> str | None:
    return getattr(column.type.dialect_impl(dialect), "collation", None)


def test_each_text_column_has_the_collation_its_model_declares(migrated_database_url):
    engine = create_database_engine(migrated_database_url)
    try:
        if engine.dialect.name not in MYSQL:
            pytest.skip("only MySQL gives columns a collation of their own")
        stored = _collations(engine)
        table_defaults = _table_collations(engine)
        exact = 0
        for table in Base.metadata.tables.values():
            for column in table.columns:
                collation = stored[(table.name, column.name)]
                if collation is None:  # not a text column
                    continue
                declared = _declared_collation(column, engine.dialect)
                expected = declared or table_defaults[table.name]
                assert collation == expected, (table.name, column.name)
                exact += declared is not None
        assert exact > 50
    finally:
        engine.dispose()


def test_identifiers_differing_only_in_case_or_accent_are_distinct(migrated_database_url):
    engine = create_database_engine(migrated_database_url)
    names = ["app.tasks.SendEmail", "app.tasks.sendemail", "geo.Zürich", "geo.Zurich"]
    try:
        with engine.begin() as connection:
            for i, name in enumerate(names):
                connection.execute(
                    TaskRegistryDB.__table__.insert(),
                    {"id": f"collation-{i}", "name": name, "tags": []},
                )
        with engine.connect() as connection:
            for name in names:
                found = connection.execute(
                    TaskRegistryDB.__table__.select().where(TaskRegistryDB.name == name)
                ).all()
                assert [row.name for row in found] == [name]
            # Searches stay case-insensitive everywhere.
            found = connection.execute(
                TaskRegistryDB.__table__.select().where(TaskRegistryDB.name.ilike("%SENDEMAIL%"))
            ).all()
            assert sorted(row.name for row in found) == names[:2]
        with engine.begin() as connection:
            connection.execute(
                TaskRegistryDB.__table__.delete().where(TaskRegistryDB.id.like("collation-%"))
            )
    finally:
        engine.dispose()


def test_mysql_upgrade_keeps_rows_and_downgrade_refuses_to_merge_them(tmp_path):
    url = fresh_database_url(tmp_path)
    engine = create_database_engine(url)
    try:
        if engine.dialect.name not in MYSQL:
            pytest.skip("the collation change runs on MySQL only")
        _migrate(url, "upgrade", BEFORE)
        with engine.begin() as connection:
            for task_id, name in (("t1", "app.SendEmail"), ("t2", "app.sendemail")):
                connection.execute(
                    text(
                        "INSERT INTO task_events (task_id, task_name, event_type, timestamp) "
                        "VALUES (:task_id, :name, 'task-received', '2026-12-01 12:00:00')"
                    ),
                    {"task_id": task_id, "name": name},
                )
            # A child row that matched its parent only case-insensitively.
            connection.execute(
                text(
                    "INSERT INTO task_actions (id, action_type, status, created_at, "
                    "original_task_ids) VALUES ('action-a', 'rerun', 'done', "
                    "'2026-12-01 12:00:00', '[]')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO task_action_items (action_id, original_task_id, outcome, "
                    "created_at, updated_at) VALUES ('ACTION-A', 't1', 'created', "
                    "'2026-12-01 12:00:00', '2026-12-01 12:00:00')"
                )
            )
            loose = connection.execute(
                text("SELECT COUNT(*) FROM task_events WHERE task_name = 'app.sendemail'")
            ).scalar_one()
        assert loose == 2  # the released schema merged them

        _migrate(url, "upgrade", "head")
        with engine.begin() as connection:
            exact = connection.execute(
                text("SELECT COUNT(*) FROM task_events WHERE task_name = 'app.sendemail'")
            ).scalar_one()
            action_id = connection.execute(
                text("SELECT action_id FROM task_action_items")
            ).scalar_one()
            connection.execute(
                TaskRegistryDB.__table__.insert(),
                [
                    {"id": "r1", "name": "app.SendEmail", "tags": []},
                    {"id": "r2", "name": "app.sendemail", "tags": []},
                ],
            )
        assert exact == 1
        assert action_id == "action-a"
        exact_collation = _collations(engine)[("task_registry", "name")]

        refused = alembic(url, "downgrade", BEFORE)
        assert refused.returncode != 0
        assert "task_registry" in refused.stderr and "app." in refused.stderr
        # Nothing changed: still at head, still exact, both rows there.
        assert _collations(engine)[("task_registry", "name")] == exact_collation
        with engine.connect() as connection:
            assert connection.execute(text("SELECT COUNT(*) FROM task_registry")).scalar() == 2

        with engine.begin() as connection:
            connection.execute(text("DELETE FROM task_registry WHERE id = 'r2'"))
        _migrate(url, "downgrade", BEFORE)
        table_default = _table_collations(engine)["task_registry"]
        assert _collations(engine)[("task_registry", "name")] == table_default
        assert _collations(engine)[("task_events", "task_name")] == table_default
        with engine.connect() as connection:
            assert connection.execute(text("SELECT COUNT(*) FROM task_events")).scalar() == 2

        _migrate(url, "upgrade", "head")
        assert _collations(engine)[("task_registry", "name")] == exact_collation
    finally:
        engine.dispose()


def test_models_declare_an_exact_collation_only_for_mysql():
    from sqlalchemy.dialects import mysql, postgresql, sqlite

    column = TaskEventDB.__table__.c.task_name
    assert _declared_collation(column, mysql.dialect()) == "utf8mb4_0900_bin"
    assert _declared_collation(column, postgresql.dialect()) is None
    assert _declared_collation(column, sqlite.dialect()) is None
    assert _declared_collation(TaskEventDB.__table__.c.exception, mysql.dialect()) is None
