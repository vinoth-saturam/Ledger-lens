"""the AI recommendations of each subject area, for its report

Revision ID: 0015
Revises: 0014
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | None = None
depends_on: str | None = None

JSON = sa.JSON().with_variant(sa.dialects.postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "recommendations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "dataset_id",
            sa.Integer(),
            sa.ForeignKey("datasets.id"),
            nullable=False,
        ),
        sa.Column("area_key", sa.String(125), nullable=False),
        sa.Column(
            "run_id", sa.Integer(), sa.ForeignKey("runs.id", ondelete="SET NULL")
        ),
        sa.Column("source", sa.String(8), nullable=False, server_default="rules"),
        sa.Column("content", JSON, nullable=False, server_default="{}"),
        sa.Column("written_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "dataset_id", "area_key", name="uq_recommendations_dataset_id"
        ),
    )
    op.create_index("ix_recommendations_dataset_id", "recommendations", ["dataset_id"])


def downgrade() -> None:
    op.drop_index("ix_recommendations_dataset_id", table_name="recommendations")
    op.drop_table("recommendations")
