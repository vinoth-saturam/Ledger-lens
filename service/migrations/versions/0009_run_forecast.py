"""the recovery forecast belongs to the run, not to its findings

Revision ID: 0009
Revises: 0008
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | None = None
depends_on: str | None = None

JSON = sa.JSON().with_variant(sa.dialects.postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.add_column(
        "runs", sa.Column("forecast", JSON, nullable=False, server_default="[]")
    )
    with op.batch_alter_table("run_findings") as table:
        table.drop_column("forecast")


def downgrade() -> None:
    op.add_column(
        "run_findings", sa.Column("forecast", JSON, nullable=False, server_default="{}")
    )
    with op.batch_alter_table("runs") as table:
        table.drop_column("forecast")
