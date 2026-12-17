"""a run keeps the promotion pass-through step's estimate per price-cut agreement

Revision ID: 0018
Revises: 0017
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0018"
down_revision: str | None = "0017"
branch_labels: str | None = None
depends_on: str | None = None

JSON = sa.JSON().with_variant(sa.dialects.postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.add_column(
        "runs", sa.Column("pass_through", JSON, nullable=False, server_default="[]")
    )


def downgrade() -> None:
    with op.batch_alter_table("runs") as table:
        table.drop_column("pass_through")
