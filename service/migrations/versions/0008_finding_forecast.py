"""a held case carries the recovery forecast made for it

Revision ID: 0008
Revises: 0007
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | None = None
depends_on: str | None = None

JSON = sa.JSON().with_variant(sa.dialects.postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.add_column(
        "run_findings",
        sa.Column("forecast", JSON, nullable=False, server_default="{}"),
    )


def downgrade() -> None:
    with op.batch_alter_table("run_findings") as table:
        table.drop_column("forecast")
