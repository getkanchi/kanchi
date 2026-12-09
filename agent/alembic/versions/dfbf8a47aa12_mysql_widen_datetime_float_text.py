"""MySQL: keep what SQLite and PostgreSQL keep, and compare identifiers exactly.

Revision ID: dfbf8a47aa12
Revises: 7e3b9c1d4f20
Create Date: 2026-12-01 00:00:00.000000

Three MySQL column types kept less than the other two databases:

- DATETIME without a precision stores whole seconds and rounds: 12:00:17.968 became
  12:00:18, so events within one second had no order and runtimes computed from
  timestamps were off. Now DATETIME(6).
- FLOAT is single precision, about seven significant digits: a runtime of 1234.56789 s
  came back as 1234.57. Now DOUBLE.
- TEXT holds at most 64 KB: an event whose traceback or exception was longer failed to
  save and was lost. Now MEDIUMTEXT (16 MB).

And MySQL's default collation (utf8mb4_0900_ai_ci) compares text without regard to case
or accents, so every equality, IN list, join, GROUP BY and unique index on an identifier
merged values the other two keep apart: two task names, task ids, hosts or queues that
differ only in case were one. Ingest lost every event of a task whose name differed only
in case from a registered one (a duplicate key on task_registry.name). The identifier
columns (EXACT_COLUMNS) now use utf8mb4_0900_bin (utf8mb4_nopad_bin on MariaDB), which
compares code points and does not pad trailing spaces, as SQLite and PostgreSQL do. Text
written for people (exceptions, tracebacks, messages, descriptions, display names, and
the unique names people give environments and action configurations) keeps the table's
collation, so it still compares and searches case-insensitively.

Values already stored keep what MySQL kept of them (rounded seconds, single precision);
new values keep everything. Rows that the old collation merged stay as they are: the
events of two task names differing only in case keep their own spelling and are now
counted apart, and a daily statistics row that counted both stays one row.

The new collation cannot break a unique index or primary key: its equality is identity,
so values that were distinct under any collation stay distinct. Foreign keys can break
the other way: a child row whose value matches its parent only case-insensitively
(task_action_items.action_id 'ABC' for task_actions.id 'abc') would lose its parent, so
the upgrade first rewrites such a child value to the parent's spelling. Kanchi writes
these ids as lower-case UUIDs, so this finds nothing in practice. Both sides of a foreign
key must have the same collation, so foreign key checks are off while the tables change.

MySQL only; SQLite and PostgreSQL are not touched.

Cost: MySQL cannot change a column type or collation in place, so each table is copied
once (all of its columns in one ALTER TABLE). The copy blocks writes to that table, not
reads, for as long as it takes; task_events and task_latest are the large ones (about
16 s per million events on a laptop SSD). Kanchi runs its migrations before it starts
consuming events, so only an older process still running next to it (a rolling deploy)
would wait. The copy needs free disk space about the size of the table and its indexes.

The columns are found by inspecting the database, keeping each one's type, nullability
and default and turning a CURRENT_TIMESTAMP default into CURRENT_TIMESTAMP(6) (MySQL
requires the default to carry the column's precision). A column that already has the
wider type or the exact collation is left alone, so the migration can be re-run after a
partial failure.

Downgrade narrows the columns again: it rounds timestamps to the second and runtimes to
single precision, and fails (MySQL strict mode) if a text value is longer than 64 KB. It
gives the identifier columns the table's default collation back. Before changing
anything it refuses, listing them, if rows that are distinct now would be duplicates
under that collation (task names 'SendEmail' and 'sendemail' in task_registry): rename
or delete those rows and downgrade again.
"""

import logging
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql
from sqlalchemy.engine.interfaces import ReflectedColumn

# revision identifiers, used by Alembic.
revision: str = "dfbf8a47aa12"
down_revision: str | None = "7e3b9c1d4f20"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

logger = logging.getLogger("alembic.runtime.migration")

# The identifier columns at this revision; database.exact_string() in the models.
EXACT_COLUMNS: dict[str, tuple[str, ...]] = {
    "action_configs": ("id", "action_type"),
    "app_settings": ("key", "value_type", "category"),
    "environments": ("id",),
    "retry_relationships": ("task_id", "original_id"),
    "task_action_items": (
        "action_id",
        "original_task_id",
        "original_task_name",
        "outcome",
        "reason_code",
        "rerun_task_id",
        "rerun_task_name",
        "attempted_task_id",
        "rerun_kind",
        "skip_category",
        "review_fingerprint",
        "target_queue",
    ),
    "task_actions": ("id", "action_type", "status", "initiated_by_user_id", "initiated_session_id"),
    "task_daily_stats": ("task_name",),
    "task_events": (
        "task_id",
        "task_name",
        "event_type",
        "hostname",
        "worker_name",
        "queue",
        "exchange",
        "routing_key",
        "root_id",
        "parent_id",
        "eta",
        "expires",
        "retry_of",
    ),
    "task_latest": (
        "task_id",
        "task_name",
        "event_type",
        "hostname",
        "worker_name",
        "queue",
        "exchange",
        "routing_key",
        "root_id",
        "parent_id",
        "eta",
        "expires",
        "retry_of",
    ),
    "task_progress_events": ("task_id", "task_name", "step_key"),
    "task_progress_latest": ("task_id", "task_name", "step_key"),
    "task_registry": ("id", "name"),
    "task_rerun_relationships": ("original_task_id", "rerun_task_id", "action_id"),
    "task_resolutions": ("task_id",),
    "task_steps": ("task_id", "task_name"),
    "user_sessions": (
        "session_id",
        "user_id",
        "auth_provider",
        "access_token_hash",
        "refresh_token_hash",
        "active_environment_id",
    ),
    "users": ("id", "email", "provider", "provider_account_id"),
    "worker_events": ("hostname", "event_type", "status"),
    "workflow_executions": ("workflow_id", "trigger_type", "status", "circuit_breaker_key"),
    "workflows": ("id", "trigger_type"),
}


def _is_narrow(column_type) -> bool:
    if isinstance(column_type, mysql.DATETIME):
        return not column_type.fsp
    return isinstance(column_type, mysql.TEXT | mysql.FLOAT)


def _is_wide(column_type) -> bool:
    if isinstance(column_type, mysql.DATETIME):
        return column_type.fsp == 6
    return isinstance(column_type, mysql.MEDIUMTEXT | mysql.DOUBLE)


def _target_type(column_type, widen: bool) -> str:
    if isinstance(column_type, mysql.DATETIME):
        return "DATETIME(6)" if widen else "DATETIME"
    if isinstance(column_type, mysql.TEXT | mysql.MEDIUMTEXT):
        return "MEDIUMTEXT" if widen else "TEXT"
    return "DOUBLE" if widen else "FLOAT"


def _exact_collation(bind) -> str:
    return "utf8mb4_nopad_bin" if bind.dialect.is_mariadb else "utf8mb4_0900_bin"


def _table_collations(bind) -> dict[str, tuple[str, str]]:
    """Each table's default character set and collation."""
    rows = bind.execute(
        sa.text(
            "SELECT t.TABLE_NAME, c.CHARACTER_SET_NAME, t.TABLE_COLLATION "
            "FROM information_schema.TABLES t "
            "JOIN information_schema.COLLATIONS c ON c.COLLATION_NAME = t.TABLE_COLLATION "
            "WHERE t.TABLE_SCHEMA = DATABASE()"
        )
    )
    return {table: (charset, collation) for table, charset, collation in rows}


def _column_collations(bind) -> dict[tuple[str, str], tuple[str, str | None]]:
    """(table, column) -> (COLUMN_TYPE, COLLATION_NAME) for every column."""
    rows = bind.execute(
        sa.text(
            "SELECT TABLE_NAME, COLUMN_NAME, COLUMN_TYPE, COLLATION_NAME "
            "FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE()"
        )
    )
    return {
        (table, column): (column_type, collation) for table, column, column_type, collation in rows
    }


def _modify(preparer, column: ReflectedColumn, target: str, widen: bool) -> str:
    clause = f"MODIFY {preparer.quote(column['name'])} {target}"
    clause += " NULL" if column["nullable"] else " NOT NULL"
    default = column.get("default")
    if default is not None:
        if str(default).upper().startswith("CURRENT_TIMESTAMP"):
            default = "CURRENT_TIMESTAMP(6)" if widen else "CURRENT_TIMESTAMP"
        clause += f" DEFAULT {default}"
    return clause


def _foreign_keys(inspector) -> list[tuple[str, str, str, str]]:
    """(child table, child column, parent table, parent column) of every foreign key."""
    keys = []
    for table in inspector.get_table_names():
        for key in inspector.get_foreign_keys(table):
            for child, parent in zip(
                key["constrained_columns"], key["referred_columns"], strict=True
            ):
                keys.append((table, child, key["referred_table"], parent))
    return keys


def _adopt_parent_spelling(bind, preparer, foreign_keys) -> None:
    """Give a child value its parent's exact spelling where they match only loosely."""
    q = preparer.quote
    for child_table, child, parent_table, parent in foreign_keys:
        if child not in EXACT_COLUMNS.get(child_table, ()):
            continue
        result = bind.execute(
            sa.text(
                f"UPDATE {q(child_table)} c JOIN {q(parent_table)} p "
                f"ON p.{q(parent)} = c.{q(child)} "
                f"SET c.{q(child)} = p.{q(parent)} "
                f"WHERE CAST(c.{q(child)} AS BINARY) <> CAST(p.{q(parent)} AS BINARY)"
            )
        )
        if result.rowcount:
            logger.info(
                "%s.%s: %d values rewritten to the spelling of %s.%s",
                child_table,
                child,
                result.rowcount,
                parent_table,
                parent,
            )


def _unique_keys(inspector, table: str) -> list[tuple[str, list[str]]]:
    keys = []
    primary = inspector.get_pk_constraint(table)
    if primary.get("constrained_columns"):
        keys.append(("PRIMARY", primary["constrained_columns"]))
    for index in inspector.get_indexes(table):
        if index.get("unique"):
            keys.append((index["name"], index["column_names"]))
    for constraint in inspector.get_unique_constraints(table):
        keys.append((constraint["name"], constraint["column_names"]))
    return keys


def _refuse_loose_duplicates(bind, preparer, inspector, table_collations) -> None:
    """Fail before any change if a unique key would hold duplicates in the old collation."""
    q = preparer.quote
    problems = []
    for table, exact in sorted(EXACT_COLUMNS.items()):
        if table not in table_collations:
            continue
        charset, collation = table_collations[table]
        seen = set()
        for name, columns in _unique_keys(inspector, table):
            if not set(columns) & set(exact) or tuple(columns) in seen:
                continue
            seen.add(tuple(columns))
            grouped = ", ".join(
                f"CONVERT({q(c)} USING {charset}) COLLATE {collation}" if c in exact else q(c)
                for c in columns
            )
            not_null = " AND ".join(f"{q(c)} IS NOT NULL" for c in columns)
            rows = bind.execute(
                sa.text(
                    f"SELECT MIN({q(columns[0])}), COUNT(*) FROM {q(table)} WHERE {not_null} "
                    f"GROUP BY {grouped} HAVING COUNT(*) > 1 LIMIT 5"
                )
            ).all()
            for value, count in rows:
                problems.append(f"{table} {name} ({', '.join(columns)}): {value!r} x{count}")
    if problems:
        raise RuntimeError(
            "Cannot downgrade: these rows are distinct now but would be duplicates under "
            "the case-insensitive collation. Rename or delete them, then downgrade again:\n  "
            + "\n  ".join(problems)
        )


def _alter_columns(widen: bool) -> None:
    bind = op.get_bind()
    if bind.dialect.name not in ("mysql", "mariadb"):
        return

    preparer = bind.dialect.identifier_preparer
    inspector = sa.inspect(bind)
    exact_collation = _exact_collation(bind)
    table_collations = _table_collations(bind)
    column_collations = _column_collations(bind)
    foreign_keys = _foreign_keys(inspector)
    if widen:
        _adopt_parent_spelling(bind, preparer, foreign_keys)
    else:
        _refuse_loose_duplicates(bind, preparer, inspector, table_collations)

    selected = _is_narrow if widen else _is_wide
    statements = []
    for table in sorted(inspector.get_table_names()):
        exact = EXACT_COLUMNS.get(table, ())
        clauses = []
        for column in inspector.get_columns(table):
            column_type = column["type"]
            if selected(column_type):
                target = _target_type(column_type, widen)
                clauses.append(_modify(preparer, column, target, widen))
                continue
            if column["name"] not in exact:
                continue
            declared, collation = column_collations[(table, column["name"])]
            if widen and collation != exact_collation:
                target = f"{declared} COLLATE {exact_collation}"
            elif not widen and collation == exact_collation:
                charset, table_collation = table_collations[table]
                target = f"{declared} CHARACTER SET {charset} COLLATE {table_collation}"
            else:
                continue
            clauses.append(_modify(preparer, column, target, widen))
        if clauses:
            statements.append(f"ALTER TABLE {preparer.quote(table)} {', '.join(clauses)}")

    if not statements:
        return
    # Both sides of a foreign key must have the same collation, and MySQL refuses to
    # change either side alone while the checks are on.
    op.execute("SET foreign_key_checks = 0")
    try:
        for statement in statements:
            op.execute(statement)
    finally:
        op.execute("SET foreign_key_checks = 1")


def upgrade() -> None:
    _alter_columns(widen=True)


def downgrade() -> None:
    _alter_columns(widen=False)
