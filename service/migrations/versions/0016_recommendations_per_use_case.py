"""the AI recommendations are kept per use case, so two canvases never show each other's

Revision ID: 0016
Revises: 0015
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0016"
down_revision: str | None = "0015"
branch_labels: str | None = None
depends_on: str | None = None

OLD = "uq_recommendations_dataset_id"
NEW = "uq_recommendations_use_case"


def upgrade() -> None:
    with op.batch_alter_table("recommendations") as table:
        table.add_column(sa.Column("use_case_id", sa.Integer(), nullable=True))
        table.create_foreign_key(
            "fk_recommendations_use_case_id", "use_cases", ["use_case_id"], ["id"]
        )
        table.drop_constraint(OLD, type_="unique")
        table.create_unique_constraint(NEW, ["dataset_id", "use_case_id", "area_key"])
    op.execute(
        "UPDATE recommendations SET use_case_id = "
        "(SELECT runs.use_case_id FROM runs WHERE runs.id = recommendations.run_id)"
    )


def downgrade() -> None:
    # Two use cases may have advice for one area, which the old table cannot hold. The next run writes it again
    op.execute("DELETE FROM recommendations")
    with op.batch_alter_table("recommendations") as table:
        table.drop_constraint(NEW, type_="unique")
        table.drop_constraint("fk_recommendations_use_case_id", type_="foreignkey")
        table.drop_column("use_case_id")
        table.create_unique_constraint(OLD, ["dataset_id", "area_key"])
