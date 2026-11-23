"""Keep microseconds in every MySQL datetime column (DATETIME to DATETIME(6)).

Revision ID: dfbf8a47aa12
Revises: 7e3b9c1d4f20
Create Date: 2026-12-01 00:00:00.000000

MySQL's DATETIME without a precision stores whole seconds and rounds: 12:00:17.968
becomes 12:00:18. Every timestamp Kanchi stored on MySQL lost its sub-second part, so
events within one second had no order and runtimes computed from timestamps were off.
The models now declare DATETIME(6) on MySQL; this widens the columns of an existing
database. Values already stored stay rounded; new values keep their microseconds.

MySQL only; SQLite and PostgreSQL already keep microseconds and are not touched.

Cost: MySQL cannot change a column type in place, so each table with a datetime column
is copied once (all of its datetime columns in one ALTER TABLE). The copy blocks writes
to that table, not reads, for as long as it takes; task_events and task_latest are the
large ones. Kanchi runs its migrations before it starts consuming events, so only an
older process still running next to it (a rolling deploy) would wait. The copy needs
free disk space about the size of the table and its indexes.

The columns are found by inspecting the database, keeping each one's nullability and
turning a CURRENT_TIMESTAMP default into CURRENT_TIMESTAMP(6) (MySQL requires the
default to carry the column's precision). A column that is already DATETIME(6) is left
alone, so the migration can be re-run after a partial failure.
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


def _alter_datetime_columns(from_fsp: int, to_fsp: int) -> None:
    bind = op.get_bind()
    if bind.dialect.name not in ("mysql", "mariadb"):
        return

    preparer = bind.dialect.identifier_preparer
    inspector = sa.inspect(bind)
    to_type = f"DATETIME({to_fsp})" if to_fsp else "DATETIME"
    for table in sorted(inspector.get_table_names()):
        clauses = []
        for column in inspector.get_columns(table):
            column_type = column["type"]
            if not isinstance(column_type, mysql.DATETIME):
                continue
            if (column_type.fsp or 0) != from_fsp:
                continue
            clause = f"MODIFY {preparer.quote(column['name'])} {to_type}"
            clause += " NULL" if column["nullable"] else " NOT NULL"
            default = column.get("default")
            if default is not None:
                if str(default).upper().startswith("CURRENT_TIMESTAMP"):
                    default = f"CURRENT_TIMESTAMP({to_fsp})" if to_fsp else "CURRENT_TIMESTAMP"
                clause += f" DEFAULT {default}"
            clauses.append(clause)
        if clauses:
            op.execute(f"ALTER TABLE {preparer.quote(table)} {', '.join(clauses)}")


def upgrade() -> None:
    _alter_datetime_columns(from_fsp=0, to_fsp=6)


def downgrade() -> None:
    # Rounds every stored value to the second again.
    _alter_datetime_columns(from_fsp=6, to_fsp=0)
