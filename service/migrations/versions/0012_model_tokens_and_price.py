"""a run and its steps keep model tokens, and the run keeps the price its cost used

Revision ID: 0012
Revises: 0011
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | None = None
depends_on: str | None = None


def _int(name: str) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(name, sa.Integer(), nullable=False, server_default="0")


def upgrade() -> None:
    op.add_column("runs", _int("input_tokens"))
    op.add_column("runs", _int("output_tokens"))
    op.add_column(
        "runs",
        sa.Column(
            "price_in_per_mtok", sa.Numeric(10, 4), nullable=False, server_default="0"
        ),
    )
    op.add_column(
        "runs",
        sa.Column(
            "price_out_per_mtok", sa.Numeric(10, 4), nullable=False, server_default="0"
        ),
    )
    op.add_column(
        "runs",
        sa.Column(
            "price_is_placeholder",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )
    op.add_column("run_steps", _int("input_tokens"))
    op.add_column("run_steps", _int("output_tokens"))


def downgrade() -> None:
    with op.batch_alter_table("run_steps") as table:
        table.drop_column("output_tokens")
        table.drop_column("input_tokens")
    with op.batch_alter_table("runs") as table:
        for name in (
            "price_is_placeholder",
            "price_out_per_mtok",
            "price_in_per_mtok",
            "output_tokens",
            "input_tokens",
        ):
            table.drop_column(name)
