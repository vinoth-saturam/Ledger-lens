"""a run keeps the promotion reorder step's proposal per agreement

Revision ID: 0013
Revises: 0012
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | None = None
depends_on: str | None = None

JSON = sa.JSON().with_variant(sa.dialects.postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.add_column(
        "runs", sa.Column("reorder", JSON, nullable=False, server_default="[]")
    )


def downgrade() -> None:
    with op.batch_alter_table("runs") as table:
        table.drop_column("reorder")
