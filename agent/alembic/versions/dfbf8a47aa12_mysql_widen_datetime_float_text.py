"""Widen MySQL's datetime, float and text columns to what SQLite and PostgreSQL keep.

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

Values already stored keep what MySQL kept of them (rounded seconds, single precision);
new values keep everything. MySQL only; SQLite and PostgreSQL are not touched.

Cost: MySQL cannot change a column type in place, so each table is copied once (all of
its columns in one ALTER TABLE). The copy blocks writes to that table, not reads, for
as long as it takes; task_events and task_latest are the large ones (about 16 s per
million events on a laptop SSD). Kanchi runs its migrations before it starts consuming
events, so only an older process still running next to it (a rolling deploy) would
wait. The copy needs free disk space about the size of the table and its indexes.

The columns are found by inspecting the database, keeping each one's nullability and
turning a CURRENT_TIMESTAMP default into CURRENT_TIMESTAMP(6) (MySQL requires the
default to carry the column's precision). A column that already has the wider type is
left alone, so the migration can be re-run after a partial failure.

Downgrade narrows the columns again: it rounds timestamps to the second and runtimes to
single precision, and fails (MySQL strict mode) if a text value is longer than 64 KB.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

# revision identifiers, used by Alembic.
revision: str = "dfbf8a47aa12"
down_revision: str | None = "7e3b9c1d4f20"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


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


def _alter_columns(widen: bool) -> None:
    bind = op.get_bind()
    if bind.dialect.name not in ("mysql", "mariadb"):
        return

    preparer = bind.dialect.identifier_preparer
    inspector = sa.inspect(bind)
    selected = _is_narrow if widen else _is_wide
    for table in sorted(inspector.get_table_names()):
        clauses = []
        for column in inspector.get_columns(table):
            column_type = column["type"]
            if not selected(column_type):
                continue
            target = _target_type(column_type, widen)
            clause = f"MODIFY {preparer.quote(column['name'])} {target}"
            clause += " NULL" if column["nullable"] else " NOT NULL"
            default = column.get("default")
            if default is not None:
                if str(default).upper().startswith("CURRENT_TIMESTAMP"):
                    default = "CURRENT_TIMESTAMP(6)" if widen else "CURRENT_TIMESTAMP"
                clause += f" DEFAULT {default}"
            clauses.append(clause)
        if clauses:
            op.execute(f"ALTER TABLE {preparer.quote(table)} {', '.join(clauses)}")


def upgrade() -> None:
    _alter_columns(widen=True)


def downgrade() -> None:
    _alter_columns(widen=False)
