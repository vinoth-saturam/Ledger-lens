"""a run reports its plan and each step's state while it runs

Revision ID: 0007
Revises: 0006
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | None = None
depends_on: str | None = None

JSON = sa.JSON().with_variant(sa.dialects.postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.add_column(
        "runs", sa.Column("progress", JSON, nullable=False, server_default="{}")
    )


def downgrade() -> None:
    with op.batch_alter_table("runs") as table:
        table.drop_column("progress")
