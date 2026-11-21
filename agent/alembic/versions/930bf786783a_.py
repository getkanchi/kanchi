"""empty message

Revision ID: 930bf786783a
Revises: 12c3d5e7a9b0, 54d8e9d7ab8c
Create Date: 2025-12-13 20:28:27.662199

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "930bf786783a"
down_revision: str | None = ("12c3d5e7a9b0", "54d8e9d7ab8c")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
