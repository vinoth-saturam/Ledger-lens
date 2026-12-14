"""a made subject area remembers the subject area it was copied from

Revision ID: 0014
Revises: 0013
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column(
        "subject_areas",
        sa.Column("copied_from", sa.String(60), nullable=False, server_default=""),
    )


def downgrade() -> None:
    with op.batch_alter_table("subject_areas") as table:
        table.drop_column("copied_from")
