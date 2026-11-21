"""empty message

Revision ID: ff4d89c580cc
Revises: 43d4f43f63e5, aa2f5bfc1d02
Create Date: 2025-11-23 13:32:21.343501

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "ff4d89c580cc"
down_revision: str | None = ("43d4f43f63e5", "aa2f5bfc1d02")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
