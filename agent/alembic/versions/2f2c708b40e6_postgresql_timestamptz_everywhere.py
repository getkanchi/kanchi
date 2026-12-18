"""Give the five PostgreSQL timestamp columns without a time zone one (timestamptz).

Revision ID: 2f2c708b40e6
Revises: dfbf8a47aa12
Create Date: 2026-12-01 00:00:00.000000

The first migration created task_events.timestamp, task_events.orphaned_at,
worker_events.timestamp and retry_relationships.created_at/updated_at as
``timestamp without time zone``; every other timestamp column, and every model, has a
time zone. PostgreSQL converts between the two with the session's TimeZone setting, so
comparing task_events.timestamp with task_latest.timestamp, or writing a UTC instant into
one of these columns, gave different answers on a server whose time zone is not UTC.

Which instant does a stored value mean? Kanchi has bound aware UTC datetimes since
revision 2aad51a773a9 (whose PostgreSQL branch changed nothing), and PostgreSQL stores an
aware value in a column without a time zone as wall-clock time in the session's zone,
which was the database's default zone. So on a server whose zone is UTC (the official
Docker image) the values are UTC; on a server in, say, Europe/Vienna an event at 12:00
UTC was stored as 13:00, and earlier versions showed it an hour late. The conversion
therefore reads each value in the database's default zone (``pg_settings.reset_val``
for TimeZone, which Kanchi's own ``SET TIME ZONE 'UTC'`` does not change): every row
gets back the instant Kanchi meant when it wrote it, and on a non-UTC server the times
shown move by the zone's offset, to the right values. To keep the values exactly as
earlier versions showed them instead, set the database's zone to UTC before upgrading
(``ALTER DATABASE kanchi SET timezone TO 'UTC'``). Rows written by versions before
2aad51a773a9 (naive UTC) and wall-clock times in a daylight-saving fold cannot be told
apart; they may move by the offset or by one hour.

Cost: with the default zone UTC, PostgreSQL 12 and later change the type without
rewriting the table and only rebuild the indexes on the column: 1.4 s for 300 000
events and 30 000 heartbeats on a laptop. With another zone every row changes, so the
table is rewritten. Both hold an ACCESS EXCLUSIVE lock on the table (reads and writes
wait) for the duration.

PostgreSQL only; SQLite has no such type and MySQL's DATETIME is handled separately.
A column that already has a time zone is skipped.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "2f2c708b40e6"
down_revision: str | None = "dfbf8a47aa12"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

COLUMNS: list[tuple[str, str]] = [
    ("task_events", "timestamp"),
    ("task_events", "orphaned_at"),
    ("worker_events", "timestamp"),
    ("retry_relationships", "created_at"),
    ("retry_relationships", "updated_at"),
]


def _alter(to_timezone: bool) -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    # The cast reads (and on downgrade writes) wall-clock times in the session's zone, so
    # the session takes the zone Kanchi's sessions had when they wrote them. set_config
    # with is_local lasts until the end of this transaction; UTC is restored below.
    zone = bind.execute(
        sa.text("SELECT reset_val FROM pg_settings WHERE name = 'TimeZone'")
    ).scalar()
    bind.execute(sa.text("SELECT set_config('TimeZone', :zone, true)"), {"zone": zone or "UTC"})
    preparer = bind.dialect.identifier_preparer
    inspector = sa.inspect(bind)
    target = "timestamp with time zone" if to_timezone else "timestamp without time zone"
    tables = sorted({table for table, _ in COLUMNS})
    for table in tables:
        existing = {column["name"]: column for column in inspector.get_columns(table)}
        clauses = []
        for column_name in (name for t, name in COLUMNS if t == table):
            column = existing.get(column_name)
            if column is None or getattr(column["type"], "timezone", None) == to_timezone:
                continue
            clauses.append(f"ALTER COLUMN {preparer.quote(column_name)} TYPE {target}")
        if clauses:
            op.execute(f"ALTER TABLE {preparer.quote(table)} {', '.join(clauses)}")
    op.execute("SET LOCAL TIME ZONE 'UTC'")


def upgrade() -> None:
    _alter(to_timezone=True)


def downgrade() -> None:
    _alter(to_timezone=False)
