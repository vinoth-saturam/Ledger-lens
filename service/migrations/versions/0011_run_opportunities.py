"""a run keeps what the revenue opportunities steps found

Revision ID: 0011
Revises: 0010
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | None = None
depends_on: str | None = None

JSON = sa.JSON().with_variant(sa.dialects.postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.add_column(
        "runs", sa.Column("opportunities", JSON, nullable=False, server_default="{}")
    )


def downgrade() -> None:
    with op.batch_alter_table("runs") as table:
        table.drop_column("opportunities")
