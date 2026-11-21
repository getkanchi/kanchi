"""empty message

Revision ID: 54d8e9d7ab8c
Revises: 0b16d5b0d4a3, 0f5b6b5dc1ad
Create Date: 2025-12-06 16:42:03.809938

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "54d8e9d7ab8c"
down_revision: str | None = ("0b16d5b0d4a3", "0f5b6b5dc1ad")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
