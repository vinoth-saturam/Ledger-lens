"""business and subject areas, the semantic layer, KPI proposals, step explanations

Revision ID: 0005
Revises: 0004
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | None = None
depends_on: str | None = None

JSON = sa.JSON().with_variant(sa.dialects.postgresql.JSONB(), "postgresql")
WHEN = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "business_areas",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("key", sa.String(60), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("user_label", sa.String(120), nullable=False),
        sa.Column("builtin", sa.Boolean(), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id")),
        sa.Column("created_at", WHEN, nullable=False),
        sa.UniqueConstraint("key", name="uq_business_areas_key"),
    )
    op.create_table(
        "subject_areas",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "business_area_id",
            sa.Integer(),
            sa.ForeignKey("business_areas.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("key", sa.String(60), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("problem", sa.Text(), nullable=False),
        sa.Column("tables", JSON, nullable=False),
        sa.Column("builtin", sa.Boolean(), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id")),
        sa.Column("created_at", WHEN, nullable=False),
        sa.UniqueConstraint(
            "business_area_id", "key", name="uq_subject_areas_business_area_id"
        ),
    )
    op.create_index(
        "ix_subject_areas_business_area_id", "subject_areas", ["business_area_id"]
    )
    op.create_table(
        "semantic_models",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "dataset_id", sa.Integer(), sa.ForeignKey("datasets.id"), nullable=False
        ),
        sa.Column(
            "run_id", sa.Integer(), sa.ForeignKey("runs.id", ondelete="SET NULL")
        ),
        sa.Column("source", sa.String(8), nullable=False),
        sa.Column("schema_hash", sa.String(64), nullable=False),
        sa.Column("model", JSON, nullable=False),
        sa.Column("draft", JSON, nullable=False),
        sa.Column("created_at", WHEN, nullable=False),
    )
    op.create_index("ix_semantic_models_dataset_id", "semantic_models", ["dataset_id"])
    op.create_table(
        "kpi_proposals",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "dataset_id", sa.Integer(), sa.ForeignKey("datasets.id"), nullable=False
        ),
        sa.Column("kpi_id", sa.String(80), nullable=False),
        sa.Column("business_area", sa.String(120), nullable=False),
        sa.Column("subject_area", sa.String(120), nullable=False),
        sa.Column("area_key", sa.String(120), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("unit", sa.String(30), nullable=False),
        sa.Column("direction", sa.String(20), nullable=False),
        sa.Column("grain", sa.String(40), nullable=False),
        sa.Column("definition", sa.Text(), nullable=False),
        sa.Column("sql", sa.Text(), nullable=False),
        sa.Column("sources", JSON, nullable=False),
        sa.Column("rationale", sa.Text(), nullable=False),
        sa.Column("value", sa.Float()),
        sa.Column("rows", sa.Integer(), nullable=False),
        sa.Column("sample", JSON, nullable=False),
        sa.Column("origin", sa.String(8), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column(
            "proposed_run_id",
            sa.Integer(),
            sa.ForeignKey("runs.id", ondelete="SET NULL"),
        ),
        sa.Column(
            "computed_run_id",
            sa.Integer(),
            sa.ForeignKey("runs.id", ondelete="SET NULL"),
        ),
        sa.Column("decided_by", sa.Integer(), sa.ForeignKey("users.id")),
        sa.Column("decided_at", WHEN),
        sa.Column("decision_note", sa.Text(), nullable=False),
        sa.Column("created_at", WHEN, nullable=False),
        sa.Column("updated_at", WHEN, nullable=False),
        sa.UniqueConstraint("dataset_id", "kpi_id", name="uq_kpi_proposals_dataset_id"),
    )
    op.create_index("ix_kpi_proposals_dataset_id", "kpi_proposals", ["dataset_id"])
    op.create_table(
        "step_explanations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("block", sa.String(60), nullable=False),
        sa.Column("version", sa.String(20), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("model", sa.String(120), nullable=False),
        sa.Column("created_at", WHEN, nullable=False),
        sa.UniqueConstraint("block", "version", name="uq_step_explanations_block"),
    )


def downgrade() -> None:
    op.drop_table("step_explanations")
    op.drop_index("ix_kpi_proposals_dataset_id", "kpi_proposals")
    op.drop_table("kpi_proposals")
    op.drop_index("ix_semantic_models_dataset_id", "semantic_models")
    op.drop_table("semantic_models")
    op.drop_index("ix_subject_areas_business_area_id", "subject_areas")
    op.drop_table("subject_areas")
    op.drop_table("business_areas")
