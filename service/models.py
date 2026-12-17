"""The application database.

Configuration:   users, auth_sessions, app_config, datasets, setting_overrides, use_cases
Messages:        notifications
Pipeline runs:   runs, run_steps, run_findings
Run KPI tables:  run_compliance, run_store_compliance, run_sales_lift
Business work:   cases, case_events, disputes
Areas:           business_areas, subject_areas
Insights:        semantic_models, kpi_proposals, step_explanations
History:         audit_log

A run's findings are a snapshot and never change. A case is the durable work item for one
deduction of one dataset: later runs update it but never undo what a person decided.
Money is NUMERIC(14,2).
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

Json = JSON().with_variant(JSONB(), "postgresql")
Money = Numeric(14, 2)

ROLES = ("admin", "analyst", "account_manager")
# "step" runs the pipeline up to one step, for looking at it: it never counts as a test.
RUN_MODES = ("test", "sandbox", "live", "step")
RUN_STATUSES = ("queued", "running", "ok", "failed")
CASE_STATUSES = (
    "open",
    "in_review",
    "waiting_info",
    "dispute_filed",
    "accepted",
    "resolved",
)
OPEN_CASE_STATUSES = ("open", "in_review", "waiting_info")
DISPUTE_STATUSES = ("filed", "won", "lost", "withdrawn", "written_off")


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(column_0_label)s",
            "uq": "uq_%(table_name)s_%(column_0_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
            "pk": "pk_%(table_name)s",
        }
    )


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    role: Mapped[str] = mapped_column(String(20))
    password_hash: Mapped[str] = mapped_column(String(200))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )


class AuthSession(Base):
    __tablename__ = "auth_sessions"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )
    expires_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))


class AppConfig(Base):
    """One row: how this installation of the use case is set up."""

    __tablename__ = "app_config"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(160))
    owner: Mapped[str] = mapped_column(String(160), default="")
    active_dataset_id: Mapped[int | None] = mapped_column(
        ForeignKey("datasets.id", ondelete="SET NULL")
    )
    setup_done: Mapped[bool] = mapped_column(Boolean, default=False)
    live_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    # Until migration 0003 the one use case lived here. Kept, unused, so nothing is lost.
    studio: Mapped[dict[str, Any] | None] = mapped_column(Json, default=None)
    studio_version: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class Dataset(Base):
    __tablename__ = "datasets"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    seed: Mapped[int | None] = mapped_column(Integer)
    as_of_date: Mapped[str] = mapped_column(String(10), default="")
    filing_limit: Mapped[Decimal | None] = mapped_column(Money)
    row_counts: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    # The last data quality check (service/quality.py); None until it is checked, or once the files change
    quality: Mapped[dict[str, Any] | None] = mapped_column(Json, default=None)
    available: Mapped[bool] = mapped_column(Boolean, default=True)


class SettingOverride(Base):
    """A block setting changed in the app, on top of usecase.yaml."""

    __tablename__ = "setting_overrides"
    __table_args__ = (UniqueConstraint("step_id", "key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    step_id: Mapped[str] = mapped_column(String(60))
    key: Mapped[str] = mapped_column(String(60))
    value: Mapped[Any] = mapped_column(Json)
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class UseCase(Base):
    """One use case as the Studio edits it (its own shape), with its edit counter."""

    __tablename__ = "use_cases"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(160), default="")
    owner: Mapped[str] = mapped_column(String(160), default="")
    spec: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    version: Mapped[int] = mapped_column(Integer, default=0)
    # Block settings an admin set on this use case's canvas: {step_id: {key: value}}.
    settings: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    live_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


KPI_STATUSES = ("proposed", "approved", "rejected")


class BusinessArea(Base):
    """A business area (who the work is for). The built-in ones are seeded from the statement."""

    __tablename__ = "business_areas"

    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(60), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(Text, default="")
    user_label: Mapped[str] = mapped_column(String(120), default="")
    builtin: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )


class SubjectArea(Base):
    """A subject area: a problem to solve, and the clean or KPI tables it looks at."""

    __tablename__ = "subject_areas"
    __table_args__ = (UniqueConstraint("business_area_id", "key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    business_area_id: Mapped[int] = mapped_column(
        ForeignKey("business_areas.id", ondelete="CASCADE"), index=True
    )
    key: Mapped[str] = mapped_column(String(60))
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(Text, default="")
    problem: Mapped[str] = mapped_column(Text, default="")
    tables: Mapped[list[str]] = mapped_column(Json, default=list)
    builtin: Mapped[bool] = mapped_column(Boolean, default=False)
    # The key of the subject area whose canvas this one was copied from ("" when it was not copied): it
    # takes that subject area's reports
    copied_from: Mapped[str] = mapped_column(String(60), default="")
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )


class SemanticModelRow(Base):
    """The semantic layer a run built for a dataset. Newest wins; older ones stay as history."""

    __tablename__ = "semantic_models"

    id: Mapped[int] = mapped_column(primary_key=True)
    dataset_id: Mapped[int] = mapped_column(ForeignKey("datasets.id"), index=True)
    run_id: Mapped[int | None] = mapped_column(
        ForeignKey("runs.id", ondelete="SET NULL")
    )
    source: Mapped[str] = mapped_column(String(8), default="rules")
    schema_hash: Mapped[str] = mapped_column(String(64), default="")
    model: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    # What the model said, kept so the next run with the same tables and areas reuses it.
    draft: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )


class KpiProposalRow(Base):
    """A suggested KPI and what the people who own the area decided about it."""

    __tablename__ = "kpi_proposals"
    __table_args__ = (UniqueConstraint("dataset_id", "kpi_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    dataset_id: Mapped[int] = mapped_column(ForeignKey("datasets.id"), index=True)
    kpi_id: Mapped[str] = mapped_column(String(80))
    business_area: Mapped[str] = mapped_column(String(120), default="")
    subject_area: Mapped[str] = mapped_column(String(120), default="")
    area_key: Mapped[str] = mapped_column(String(120), default="")
    name: Mapped[str] = mapped_column(String(160))
    unit: Mapped[str] = mapped_column(String(60), default="")
    direction: Mapped[str] = mapped_column(String(20), default="neutral")
    grain: Mapped[str] = mapped_column(String(200), default="overall")
    definition: Mapped[str] = mapped_column(Text, default="")
    sql: Mapped[str] = mapped_column(Text)
    sources: Mapped[list[str]] = mapped_column(Json, default=list)
    rationale: Mapped[str] = mapped_column(Text, default="")
    value: Mapped[float | None] = mapped_column(Float)
    rows: Mapped[int] = mapped_column(Integer, default=0)
    sample: Mapped[list[Any]] = mapped_column(Json, default=list)
    origin: Mapped[str] = mapped_column(String(8), default="rules")
    status: Mapped[str] = mapped_column(String(10), default="proposed")
    proposed_run_id: Mapped[int | None] = mapped_column(
        ForeignKey("runs.id", ondelete="SET NULL")
    )
    computed_run_id: Mapped[int | None] = mapped_column(
        ForeignKey("runs.id", ondelete="SET NULL")
    )
    decided_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    decision_note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class RecommendationRow(Base):
    """What recommend_actions_agent advises for one subject area of a use case's dataset. One row per
    area: each run that reaches the step replaces it. `content` is the block's own output for the area."""

    __tablename__ = "recommendations"
    __table_args__ = (
        UniqueConstraint(
            "dataset_id", "use_case_id", "area_key", name="uq_recommendations_use_case"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    dataset_id: Mapped[int] = mapped_column(ForeignKey("datasets.id"), index=True)
    use_case_id: Mapped[int | None] = mapped_column(
        ForeignKey("use_cases.id", name="fk_recommendations_use_case_id")
    )
    area_key: Mapped[str] = mapped_column(String(125))
    run_id: Mapped[int | None] = mapped_column(
        ForeignKey("runs.id", ondelete="SET NULL")
    )
    source: Mapped[str] = mapped_column(String(8), default="rules")
    content: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    # When the advice was written (kept while the figures stay the same) and last confirmed by a run
    written_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class StepExplanation(Base):
    """A plain-words account of what a block does in this use case, written once per block version."""

    __tablename__ = "step_explanations"
    __table_args__ = (UniqueConstraint("block", "version"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    block: Mapped[str] = mapped_column(String(60))
    version: Mapped[str] = mapped_column(String(20))
    text: Mapped[str] = mapped_column(Text)
    model: Mapped[str] = mapped_column(String(120), default="")
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )


class Notification(Base):
    """An email about a run: written to the outbox, and sent only if switched on."""

    __tablename__ = "notifications"

    id: Mapped[int] = mapped_column(primary_key=True)
    use_case_id: Mapped[int | None] = mapped_column(ForeignKey("use_cases.id"))
    run_id: Mapped[int | None] = mapped_column(ForeignKey("runs.id"))
    at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )
    recipients: Mapped[list[str]] = mapped_column(Json, default=list)
    subject: Mapped[str] = mapped_column(String(200), default="")
    status: Mapped[str] = mapped_column(String(10))  # written | sent | failed
    file: Mapped[str] = mapped_column(String(200), default="")
    detail: Mapped[str] = mapped_column(Text, default="")


class Run(Base):
    __tablename__ = "runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    dataset_id: Mapped[int] = mapped_column(ForeignKey("datasets.id"), index=True)
    mode: Mapped[str] = mapped_column(String(8))
    use_case_id: Mapped[int | None] = mapped_column(
        ForeignKey("use_cases.id"), index=True
    )
    until_step: Mapped[str] = mapped_column(String(60), default="")
    status: Mapped[str] = mapped_column(String(8), default="queued")
    record_id: Mapped[str] = mapped_column(String(40), default="")
    requested_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )
    started_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    steps_done: Mapped[int] = mapped_column(Integer, default=0)
    steps_total: Mapped[int] = mapped_column(Integer, default=0)
    current_step: Mapped[str] = mapped_column(String(60), default="")
    model: Mapped[str] = mapped_column(String(120), default="")
    model_calls: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=Decimal(0))
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    price_in_per_mtok: Mapped[Decimal] = mapped_column(
        Numeric(10, 4), default=Decimal(0)
    )
    price_out_per_mtok: Mapped[Decimal] = mapped_column(
        Numeric(10, 4), default=Decimal(0)
    )
    price_is_placeholder: Mapped[bool] = mapped_column(Boolean, default=False)
    runtime_s: Mapped[float] = mapped_column(default=0.0)
    complete: Mapped[bool] = mapped_column(Boolean, default=False)
    errors: Mapped[list[str]] = mapped_column(Json, default=list)
    log: Mapped[str] = mapped_column(Text, default="")
    settings_used: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    summary: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    agreements: Mapped[list[Any]] = mapped_column(Json, default=list)
    # While it runs: the steps this run will take, in order, and how each one ended so far
    progress: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    # The recovery forecast step's held cases, with what each needs to be shown (a run of a smaller flow
    # keeps no findings, so the forecast cannot hang off them)
    forecast: Mapped[list[Any]] = mapped_column(Json, default=list)
    # The promotion ROI step's estimate per agreement, read from the step's own output (as the forecast is)
    roi: Mapped[list[Any]] = mapped_column(Json, default=list)
    # The promotion reorder step's proposal per promotion proposed for extension, read from the step's own output
    reorder: Mapped[list[Any]] = mapped_column(Json, default=list)
    # The promotion pass-through step's estimate per price-cut agreement, read from the step's own output
    pass_through: Mapped[list[Any]] = mapped_column(Json, default=list)
    # What the revenue opportunities steps found: {"anomalies": [...], "visits": {...}, "scores": {...}}, each read from the
    # step's own output (so a run of a smaller flow keeps it too)
    opportunities: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)


class RunStep(Base):
    __tablename__ = "run_steps"
    __table_args__ = (UniqueConstraint("run_id", "position"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(
        ForeignKey("runs.id", ondelete="CASCADE"), index=True
    )
    position: Mapped[int] = mapped_column(Integer)
    step_id: Mapped[str] = mapped_column(String(60))
    block: Mapped[str] = mapped_column(String(60), default="")
    status: Mapped[str] = mapped_column(String(10))
    seconds: Mapped[float] = mapped_column(default=0.0)
    model_calls: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=Decimal(0))
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    reads: Mapped[list[Any]] = mapped_column(Json, default=list)
    writes: Mapped[list[Any]] = mapped_column(Json, default=list)
    notes: Mapped[list[str]] = mapped_column(Json, default=list)
    decisions: Mapped[list[Any]] = mapped_column(Json, default=list)
    decision_count: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str] = mapped_column(Text, default="")
    # What the step handed on, cut short: {"counts": {...}, "sample": {...}}.
    output: Mapped[dict[str, Any] | None] = mapped_column(Json, default=None)


class RunFinding(Base):
    __tablename__ = "run_findings"
    __table_args__ = (
        UniqueConstraint("run_id", "deduction_id"),
        Index("ix_run_findings_route", "run_id", "route"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"))
    deduction_id: Mapped[str] = mapped_column(String(40))
    retailer_id: Mapped[str] = mapped_column(String(40))
    invoice_id: Mapped[str] = mapped_column(String(60), default="")
    month: Mapped[str] = mapped_column(String(7))
    deducted_on: Mapped[dt.date] = mapped_column(Date)
    amount_deducted: Mapped[Decimal] = mapped_column(Money)
    stores_cited: Mapped[str] = mapped_column(Text, default="")
    reference_text: Mapped[str] = mapped_column(Text, default="")
    agreement_ids: Mapped[list[str]] = mapped_column(Json, default=list)
    finding: Mapped[str] = mapped_column(String(24))
    reason: Mapped[str] = mapped_column(String(24), default="")
    disputable_amount: Mapped[Decimal] = mapped_column(Money)
    route: Mapped[str] = mapped_column(String(12))
    exception: Mapped[str] = mapped_column(String(32), default="")
    decided_by: Mapped[str] = mapped_column(String(10), default="rules")
    deciding_file: Mapped[str] = mapped_column(String(80), default="")
    calculation: Mapped[str] = mapped_column(Text, default="")
    evidence: Mapped[list[Any]] = mapped_column(Json, default=list)


class RunCompliance(Base):
    """kpi.agreement_month_compliance as one run built it."""

    __tablename__ = "run_compliance"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(
        ForeignKey("runs.id", ondelete="CASCADE"), index=True
    )
    agreement_id: Mapped[str] = mapped_column(String(40))
    month: Mapped[str] = mapped_column(String(7))
    stores_in_scope: Mapped[int] = mapped_column(Integer)
    stores_visited: Mapped[int] = mapped_column(Integer)
    stores_complying: Mapped[int] = mapped_column(Integer)
    threshold_pct: Mapped[float] = mapped_column(Float)
    enough_visits: Mapped[bool] = mapped_column(Boolean)


class RunStoreCompliance(Base):
    """kpi.store_month_compliance as one run built it."""

    __tablename__ = "run_store_compliance"
    __table_args__ = (
        Index("ix_run_store_compliance_key", "run_id", "agreement_id", "month"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"))
    agreement_id: Mapped[str] = mapped_column(String(40))
    month: Mapped[str] = mapped_column(String(7))
    store_id: Mapped[str] = mapped_column(String(40))
    visits: Mapped[int] = mapped_column(Integer)
    mechanic_shown: Mapped[int] = mapped_column(Integer)
    out_of_stock: Mapped[int] = mapped_column(Integer)
    complies: Mapped[bool] = mapped_column(Boolean)
    visit_ids: Mapped[str] = mapped_column(Text, default="")
    override_visit_ids: Mapped[str] = mapped_column(Text, default="")
    note_quote: Mapped[str] = mapped_column(Text, default="")


class RunSalesLift(Base):
    """kpi.promo_sales_lift as one run built it, one row per week."""

    __tablename__ = "run_sales_lift"
    __table_args__ = (Index("ix_run_sales_lift_key", "run_id", "agreement_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"))
    agreement_id: Mapped[str] = mapped_column(String(40))
    week: Mapped[dt.date] = mapped_column(Date)
    units: Mapped[int] = mapped_column(Integer)
    baseline_units: Mapped[float | None] = mapped_column(Float)
    lift_pct: Mapped[float | None] = mapped_column(Float)


class Case(Base):
    __tablename__ = "cases"
    __table_args__ = (
        UniqueConstraint("dataset_id", "deduction_id"),
        Index("ix_cases_status", "dataset_id", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    dataset_id: Mapped[int] = mapped_column(ForeignKey("datasets.id"))
    deduction_id: Mapped[str] = mapped_column(String(40))
    retailer_id: Mapped[str] = mapped_column(String(40))
    month: Mapped[str] = mapped_column(String(7))
    # The latest finding for this case; run_findings keeps every earlier one.
    finding_id: Mapped[int] = mapped_column(ForeignKey("run_findings.id"))
    finding: Mapped[str] = mapped_column(String(24))
    reason: Mapped[str] = mapped_column(String(24), default="")
    exception: Mapped[str] = mapped_column(String(32), default="")
    amount_deducted: Mapped[Decimal] = mapped_column(Money)
    disputable_amount: Mapped[Decimal] = mapped_column(Money)
    status: Mapped[str] = mapped_column(String(16), default="open")
    assignee_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )
    version: Mapped[int] = mapped_column(Integer, default=1)

    __mapper_args__ = {"version_id_col": version}


class CaseEvent(Base):
    __tablename__ = "case_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[int] = mapped_column(
        ForeignKey("cases.id", ondelete="CASCADE"), index=True
    )
    at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    run_id: Mapped[int | None] = mapped_column(ForeignKey("runs.id"))
    action: Mapped[str] = mapped_column(String(32))
    from_status: Mapped[str] = mapped_column(String(16), default="")
    to_status: Mapped[str] = mapped_column(String(16), default="")
    note: Mapped[str] = mapped_column(Text, default="")


class Dispute(Base):
    __tablename__ = "disputes"
    __table_args__ = (UniqueConstraint("case_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"))
    run_id: Mapped[int | None] = mapped_column(ForeignKey("runs.id"))
    amount: Mapped[Decimal] = mapped_column(Money)
    status: Mapped[str] = mapped_column(String(12), default="filed")
    recovered_amount: Mapped[Decimal] = mapped_column(Money, default=Decimal(0))
    filed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))  # null: auto
    filed_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )
    pack_file: Mapped[str] = mapped_column(String(200), default="")
    pack_text: Mapped[str] = mapped_column(Text, default="")
    idempotency_key: Mapped[str] = mapped_column(String(64), default="")


class AuditEntry(Base):
    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(40))
    entity: Mapped[str] = mapped_column(String(40))
    entity_id: Mapped[str] = mapped_column(String(60), default="")
    detail: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
