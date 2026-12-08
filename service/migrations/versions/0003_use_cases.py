"""several use cases, step outputs and notifications

Revision ID: 0003
Revises: 0002

The one use case in app_config moves into use_cases with its history, stage and
settings, and the runs made so far are attached to it. The old columns stay.
"""

from __future__ import annotations

import datetime as dt
import json as jsonlib
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | None = None
depends_on: str | None = None

json = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")
when = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "use_cases",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("owner", sa.String(160), nullable=False),
        sa.Column("spec", json, nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("settings", json, nullable=False),
        sa.Column("live_enabled", sa.Boolean(), nullable=False),
        sa.Column("created_at", when, nullable=False),
        sa.Column("updated_at", when, nullable=False),
    )
    with op.batch_alter_table("runs") as batch:
        batch.add_column(sa.Column("use_case_id", sa.Integer(), nullable=True))
        batch.add_column(
            sa.Column("until_step", sa.String(60), nullable=False, server_default="")
        )
        batch.create_foreign_key(
            "fk_runs_use_case_id_use_cases", "use_cases", ["use_case_id"], ["id"]
        )
        batch.create_index("ix_runs_use_case_id", ["use_case_id"])
    op.add_column("run_steps", sa.Column("output", json, nullable=True))
    op.create_table(
        "notifications",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("use_case_id", sa.Integer(), nullable=True),
        sa.Column("run_id", sa.Integer(), nullable=True),
        sa.Column("at", when, nullable=False),
        sa.Column("recipients", json, nullable=False),
        sa.Column("subject", sa.String(200), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("file", sa.String(200), nullable=False),
        sa.Column("detail", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["use_case_id"],
            ["use_cases.id"],
            name="fk_notifications_use_case_id_use_cases",
        ),
        sa.ForeignKeyConstraint(
            ["run_id"], ["runs.id"], name="fk_notifications_run_id_runs"
        ),
    )
    op.create_index("ix_notifications_at", "notifications", ["at"])
    _move_the_use_case()


def _value(raw: Any) -> Any:
    """SQLite hands JSON back as text."""
    return jsonlib.loads(raw) if isinstance(raw, str) else raw


def _move_the_use_case() -> None:
    db = op.get_bind()
    row = db.execute(
        sa.text(
            "select name, owner, studio, studio_version, live_enabled "
            "from app_config where id = 1"
        )
    ).first()
    spec = _value(row.studio) if row is not None else None
    if row is None or not spec:
        return
    settings: dict[str, dict[str, Any]] = {}
    for item in db.execute(
        sa.text("select step_id, key, value from setting_overrides")
    ):
        settings.setdefault(item.step_id, {})[item.key] = _value(item.value)
    table = sa.table(
        "use_cases",
        sa.column("id", sa.Integer()),
        sa.column("name", sa.String()),
        sa.column("owner", sa.String()),
        sa.column("spec", json),
        sa.column("version", sa.Integer()),
        sa.column("settings", json),
        sa.column("live_enabled", sa.Boolean()),
        sa.column("created_at", when),
        sa.column("updated_at", when),
    )
    now = dt.datetime.now(dt.UTC)
    db.execute(
        table.insert().values(
            name=str(spec.get("title") or row.name)[:160],
            owner=row.owner,
            spec=spec,
            version=row.studio_version,
            settings=settings,
            live_enabled=bool(row.live_enabled),
            created_at=now,
            updated_at=now,
        )
    )
    first = db.execute(sa.text("select min(id) from use_cases")).scalar()
    db.execute(sa.text("update runs set use_case_id = :id"), {"id": first})


def downgrade() -> None:
    op.drop_index("ix_notifications_at", "notifications")
    op.drop_table("notifications")
    op.drop_column("run_steps", "output")
    with op.batch_alter_table("runs") as batch:
        batch.drop_index("ix_runs_use_case_id")
        batch.drop_constraint("fk_runs_use_case_id_use_cases", type_="foreignkey")
        batch.drop_column("until_step")
        batch.drop_column("use_case_id")
    op.drop_table("use_cases")
