"""KPI unit and grain come from a model: room for a full description

Revision ID: 0006
Revises: 0005
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    with op.batch_alter_table("kpi_proposals") as table:
        table.alter_column("unit", type_=sa.String(60), existing_nullable=False)
        table.alter_column("grain", type_=sa.String(200), existing_nullable=False)


def downgrade() -> None:
    with op.batch_alter_table("kpi_proposals") as table:
        table.alter_column("grain", type_=sa.String(40), existing_nullable=False)
        table.alter_column("unit", type_=sa.String(30), existing_nullable=False)
