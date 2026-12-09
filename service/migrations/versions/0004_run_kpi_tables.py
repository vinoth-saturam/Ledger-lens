"""the run's KPI tables, kept for the reports

Revision ID: 0004
Revises: 0003

Runs made before this have none: run the use case again to fill the reports.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | None = None
depends_on: str | None = None


def _run_id() -> list[sa.schema.SchemaItem]:
    return [
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("run_id", sa.Integer(), nullable=False),
    ]


def _run_fk(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["run_id"], ["runs.id"], name=f"fk_{table}_run_id_runs", ondelete="CASCADE"
    )


def upgrade() -> None:
    op.create_table(
        "run_compliance",
        *_run_id(),
        sa.Column("agreement_id", sa.String(40), nullable=False),
        sa.Column("month", sa.String(7), nullable=False),
        sa.Column("stores_in_scope", sa.Integer(), nullable=False),
        sa.Column("stores_visited", sa.Integer(), nullable=False),
        sa.Column("stores_complying", sa.Integer(), nullable=False),
        sa.Column("threshold_pct", sa.Float(), nullable=False),
        sa.Column("enough_visits", sa.Boolean(), nullable=False),
        _run_fk("run_compliance"),
    )
    op.create_index("ix_run_compliance_run_id", "run_compliance", ["run_id"])
    op.create_table(
        "run_store_compliance",
        *_run_id(),
        sa.Column("agreement_id", sa.String(40), nullable=False),
        sa.Column("month", sa.String(7), nullable=False),
        sa.Column("store_id", sa.String(40), nullable=False),
        sa.Column("visits", sa.Integer(), nullable=False),
        sa.Column("mechanic_shown", sa.Integer(), nullable=False),
        sa.Column("out_of_stock", sa.Integer(), nullable=False),
        sa.Column("complies", sa.Boolean(), nullable=False),
        sa.Column("visit_ids", sa.Text(), nullable=False),
        sa.Column("override_visit_ids", sa.Text(), nullable=False),
        sa.Column("note_quote", sa.Text(), nullable=False),
        _run_fk("run_store_compliance"),
    )
    op.create_index(
        "ix_run_store_compliance_key",
        "run_store_compliance",
        ["run_id", "agreement_id", "month"],
    )
    op.create_table(
        "run_sales_lift",
        *_run_id(),
        sa.Column("agreement_id", sa.String(40), nullable=False),
        sa.Column("week", sa.Date(), nullable=False),
        sa.Column("units", sa.Integer(), nullable=False),
        sa.Column("baseline_units", sa.Float(), nullable=True),
        sa.Column("lift_pct", sa.Float(), nullable=True),
        _run_fk("run_sales_lift"),
    )
    op.create_index(
        "ix_run_sales_lift_key", "run_sales_lift", ["run_id", "agreement_id"]
    )


def downgrade() -> None:
    op.drop_table("run_sales_lift")
    op.drop_table("run_store_compliance")
    op.drop_table("run_compliance")
