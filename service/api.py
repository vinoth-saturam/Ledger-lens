"""The HTTP API. Every route except /api/health and login needs a signed-in user.

Roles: admin (setup, settings, users, going live), analyst (runs, cases, disputes),
account_manager (reads everything and adds notes).
"""

from __future__ import annotations

import datetime as dt
import os
import re
import subprocess
import sys
from collections.abc import Iterator
from decimal import Decimal
from typing import Annotated, Any, TypeVar

from fastapi import APIRouter, Cookie, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from service import audit, cases, catalog, readiness, security
from service.config import ROOT, Config
from service.models import (
    OPEN_CASE_STATUSES,
    ROLES,
    AuditEntry,
    Case,
    CaseEvent,
    Dataset,
    Dispute,
    Run,
    RunFinding,
    RunStep,
    SettingOverride,
    User,
)

T = TypeVar("T")
COOKIE = "shelfguard_session"
router = APIRouter(prefix="/api")


# --- dependencies ---------------------------------------------------------------------


def get_config(request: Request) -> Config:
    config: Config = request.app.state.config
    return config


def get_db(request: Request) -> Iterator[Session]:
    """One transaction per request: committed on success, rolled back on an error."""
    with request.app.state.sessions() as db:
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise


# scope="function" commits before the response goes out, so a client's next request
# always sees the change.
Db = Annotated[Session, Depends(get_db, scope="function")]
Cfg = Annotated[Config, Depends(get_config)]
Token = Annotated[str | None, Cookie(alias=COOKIE)]


def current_user(db: Db, token: Token = None) -> User:
    user = security.session_user(db, token)
    if user is None:
        raise HTTPException(401, "Sign in to continue")
    return user


Me = Annotated[User, Depends(current_user)]


def require(user: User, *roles: str) -> None:
    if user.role not in roles:
        raise HTTPException(403, "Your role cannot do this")


def get_or_404(db: Session, model: type[T], ident: int) -> T:
    row = db.get(model, ident)
    if row is None:
        raise HTTPException(404, "Not found")
    return row


# --- shapes ---------------------------------------------------------------------------


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Login(Body):
    email: str = Field(max_length=254)
    password: str = Field(default="", max_length=200)


class PasswordChange(Body):
    current: str = Field(max_length=200)
    new: str = Field(max_length=200)


class UseCaseUpdate(Body):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    owner: str | None = Field(default=None, max_length=160)
    active_dataset_id: int | None = None
    setup_done: bool | None = None


class LiveSwitch(Body):
    enabled: bool


class SettingsUpdate(Body):
    values: dict[str, Any]


class NewDataset(Body):
    seed: int = Field(ge=0, le=1_000_000)


class NewRun(Body):
    dataset_id: int
    mode: str = Field(pattern="^(test|live)$")


class CaseAction(Body):
    action: str = Field(max_length=32)
    version: int
    note: str = Field(default="", max_length=2000)
    amount: Decimal | None = Field(default=None, max_digits=14, decimal_places=2)


class DisputeUpdate(Body):
    status: str = Field(max_length=12)
    recovered_amount: Decimal | None = Field(
        default=None, max_digits=14, decimal_places=2
    )
    note: str = Field(default="", max_length=2000)


class NewUser(Body):
    email: str = Field(max_length=254, pattern=r"^[^@\s]+@[^@\s]+$")
    name: str = Field(min_length=1, max_length=120)
    role: str
    password: str = Field(max_length=200)


class UserUpdate(Body):
    role: str | None = None
    active: bool | None = None
    password: str | None = Field(default=None, max_length=200)


def _time(value: dt.datetime | None) -> str | None:
    if value is None:
        return None
    return (value if value.tzinfo else value.replace(tzinfo=dt.UTC)).isoformat()


def _user(user: User) -> dict[str, Any]:
    return {
        "id": user.id,
        "email": user.email,
        "name": user.name,
        "role": user.role,
        "active": user.active,
    }


def _names(db: Session) -> dict[int, str]:
    return {u.id: u.name for u in db.scalars(select(User))}


def _dataset(row: Dataset) -> dict[str, Any]:
    return {
        "id": row.id,
        "name": row.name,
        "seed": row.seed,
        "as_of_date": row.as_of_date,
        "filing_limit": None if row.filing_limit is None else float(row.filing_limit),
        "row_counts": row.row_counts,
        "available": row.available,
    }


def _run(row: Run, names: dict[int, str]) -> dict[str, Any]:
    return {
        "id": row.id,
        "dataset_id": row.dataset_id,
        "mode": row.mode,
        "status": row.status,
        "requested_by": names.get(row.requested_by or 0, ""),
        "created_at": _time(row.created_at),
        "started_at": _time(row.started_at),
        "finished_at": _time(row.finished_at),
        "steps_done": row.steps_done,
        "steps_total": row.steps_total,
        "current_step": row.current_step,
        "model": row.model,
        "model_calls": row.model_calls,
        "cost_usd": float(row.cost_usd),
        "input_tokens": row.input_tokens,
        "output_tokens": row.output_tokens,
        "price_in_per_mtok": float(row.price_in_per_mtok),
        "price_out_per_mtok": float(row.price_out_per_mtok),
        "price_is_placeholder": row.price_is_placeholder,
        "runtime_s": row.runtime_s,
        "complete": row.complete,
        "errors": row.errors,
        "summary": row.summary,
    }


def _finding(row: RunFinding) -> dict[str, Any]:
    return {
        "id": row.id,
        "run_id": row.run_id,
        "deduction_id": row.deduction_id,
        "retailer_id": row.retailer_id,
        "invoice_id": row.invoice_id,
        "month": row.month,
        "deducted_on": row.deducted_on.isoformat(),
        "amount_deducted": float(row.amount_deducted),
        "stores_cited": row.stores_cited,
        "reference_text": row.reference_text,
        "agreement_ids": row.agreement_ids,
        "finding": row.finding,
        "reason": row.reason,
        "disputable_amount": float(row.disputable_amount),
        "route": row.route,
        "exception": row.exception,
        "decided_by": row.decided_by,
        "deciding_file": row.deciding_file,
        "calculation": row.calculation,
        "evidence": row.evidence,
    }


def _case(row: Case, names: dict[int, str]) -> dict[str, Any]:
    return {
        "id": row.id,
        "dataset_id": row.dataset_id,
        "deduction_id": row.deduction_id,
        "retailer_id": row.retailer_id,
        "month": row.month,
        "finding": row.finding,
        "reason": row.reason,
        "exception": row.exception,
        "amount_deducted": float(row.amount_deducted),
        "disputable_amount": float(row.disputable_amount),
        "status": row.status,
        "assignee": names.get(row.assignee_id or 0, ""),
        "updated_at": _time(row.updated_at),
        "version": row.version,
    }


def _dispute(row: Dispute, case: Case, names: dict[int, str]) -> dict[str, Any]:
    return {
        "id": row.id,
        "case_id": row.case_id,
        "deduction_id": case.deduction_id,
        "retailer_id": case.retailer_id,
        "month": case.month,
        "finding": case.finding,
        "reason": case.reason,
        "amount": float(row.amount),
        "recovered_amount": float(row.recovered_amount),
        "status": row.status,
        "filed_by": names.get(row.filed_by, "") if row.filed_by else "Automatic",
        "filed_at": _time(row.filed_at),
        "pack_file": row.pack_file,
    }


def _like(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


# --- sign in --------------------------------------------------------------------------


@router.get("/health")
def health(db: Db) -> dict[str, str]:
    db.execute(select(1))
    return {"status": "ok"}


@router.get("/auth/mode")
def sign_in_mode(config: Cfg) -> dict[str, str]:
    return {"mode": config.sign_in}


@router.post("/auth/login")
def login(
    body: Login, request: Request, response: Response, db: Db, config: Cfg
) -> dict[str, Any]:
    email = body.email.strip().lower()
    key = f"{request.client.host if request.client else ''}|{email}"
    throttle: security.Throttle = request.app.state.throttle
    if throttle.blocked(key):
        raise HTTPException(429, "Too many attempts. Wait a few minutes and try again")
    user = db.scalar(select(User).where(User.email == email))
    # Checked even for an unknown email, so the reply time gives nothing away.
    if config.sign_in == "email":
        right, refused = True, "No account for this email. Ask your administrator"
    else:
        # Checked even for an unknown email, so the reply time gives nothing away.
        stored = user.password_hash if user else security.UNKNOWN_USER_HASH
        right = security.verify_password(body.password, stored)
        refused = "Email or password is not right"
    if user is None or not user.active or not right:
        throttle.failed(key)
        raise HTTPException(401, refused)
    throttle.clear(key)
    token = security.start_session(db, user, config.session_hours)
    audit.record(db, user.id, "auth.login", "user", user.id)
    response.set_cookie(
        COOKIE,
        token,
        max_age=config.session_hours * 3600,
        httponly=True,
        secure=config.cookie_secure,
        samesite="strict",
    )
    return _user(user)


@router.post("/auth/logout")
def logout(response: Response, db: Db, token: Token = None) -> dict[str, bool]:
    security.end_session(db, token)
    response.delete_cookie(COOKIE)
    return {"ok": True}


@router.get("/auth/me")
def me(user: Me) -> dict[str, Any]:
    return _user(user)


@router.post("/auth/password")
def change_password(
    body: PasswordChange, response: Response, db: Db, user: Me
) -> dict[str, bool]:
    if not security.verify_password(body.current, user.password_hash):
        raise HTTPException(400, "The current password is not right")
    try:
        user.password_hash = security.hash_password(body.new)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    security.end_user_sessions(db, user.id)
    response.delete_cookie(COOKIE)
    audit.record(db, user.id, "auth.password_changed", "user", user.id)
    return {"ok": True}


# --- use case, flow, settings ---------------------------------------------------------


def _usecase(db: Session) -> dict[str, Any]:
    config = readiness.app_config(db)
    provider = os.environ.get("MODEL_PROVIDER", "").strip()
    return {
        "name": config.name,
        "owner": config.owner,
        "active_dataset_id": config.active_dataset_id,
        "setup_done": config.setup_done,
        "live_enabled": config.live_enabled,
        # Whether a model is configured, never the key.
        "model": {
            "configured": bool(provider),
            "provider": provider,
            "id": os.environ.get("MODEL_ID", "").strip() if provider else "",
        },
        **readiness.readiness(db),
    }


@router.get("/usecase")
def get_usecase(db: Db, user: Me) -> dict[str, Any]:
    return _usecase(db)


@router.put("/usecase")
def put_usecase(body: UseCaseUpdate, db: Db, user: Me) -> dict[str, Any]:
    require(user, "admin")
    config = readiness.app_config(db)
    changed = body.model_dump(exclude_unset=True, exclude_none=True)
    dataset_id = changed.get("active_dataset_id")
    if dataset_id is not None and not get_or_404(db, Dataset, dataset_id).available:
        raise HTTPException(400, "That dataset is no longer on disk")
    if dataset_id is not None and dataset_id != config.active_dataset_id:
        config.live_enabled = False  # new data is tested before it is filed on
    for key, value in changed.items():
        setattr(config, key, value)
    audit.record(db, user.id, "usecase.updated", "usecase", 1, **changed)
    db.flush()
    return _usecase(db)


@router.post("/usecase/live")
def set_live(body: LiveSwitch, db: Db, user: Me) -> dict[str, Any]:
    require(user, "admin")
    config = readiness.app_config(db)
    if body.enabled and not readiness.readiness(db)["ready"]:
        raise HTTPException(409, "Not every readiness check passes yet")
    config.live_enabled = body.enabled
    audit.record(
        db, user.id, "usecase.live_on" if body.enabled else "usecase.live_off",
        "usecase", 1,
    )  # fmt: skip
    db.flush()
    return _usecase(db)


@router.get("/flow")
def get_flow(db: Db, config: Cfg, user: Me) -> dict[str, Any]:
    return catalog.flow(db, config)


def _settings_changed(db: Session) -> None:
    """New settings must be tested again before anything is filed with them."""
    readiness.app_config(db).live_enabled = False


@router.put("/flow/steps/{step_id}/settings")
def put_settings(
    step_id: str, body: SettingsUpdate, db: Db, config: Cfg, user: Me
) -> dict[str, Any]:
    require(user, "admin")
    try:
        values = catalog.check_settings(config, step_id, body.values)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValidationError as exc:
        first = exc.errors()[0]
        raise HTTPException(
            400, f"{'.'.join(map(str, first['loc']))}: {first['msg']}"
        ) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    for key, value in values.items():
        row = db.scalar(
            select(SettingOverride).where(
                SettingOverride.step_id == step_id, SettingOverride.key == key
            )
        )
        if row is None:
            row = SettingOverride(step_id=step_id, key=key)
            db.add(row)
        row.value = value
        row.updated_by = user.id
    _settings_changed(db)
    audit.record(db, user.id, "settings.updated", "step", step_id, values=values)
    db.flush()
    return catalog.flow(db, config)


@router.delete("/flow/steps/{step_id}/settings")
def reset_settings(step_id: str, db: Db, config: Cfg, user: Me) -> dict[str, Any]:
    require(user, "admin")
    db.execute(delete(SettingOverride).where(SettingOverride.step_id == step_id))
    _settings_changed(db)
    audit.record(db, user.id, "settings.reset", "step", step_id)
    db.flush()
    return catalog.flow(db, config)


# --- data -----------------------------------------------------------------------------


@router.get("/datasets")
def get_datasets(db: Db, config: Cfg, user: Me) -> list[dict[str, Any]]:
    return [_dataset(d) for d in catalog.sync_datasets(db, config)]


@router.post("/datasets", status_code=201)
def new_dataset(
    body: NewDataset, db: Db, config: Cfg, user: Me
) -> list[dict[str, Any]]:
    """Generate made-up data with the project's generator (no model, same seed same files)."""
    require(user, "admin")
    target = config.data_root / f"seed_{body.seed}"
    if target.exists():
        raise HTTPException(409, "That seed already has a dataset")
    done = subprocess.run(
        [
            sys.executable,
            str(ROOT / "data" / "generate.py"),
            "--seed",
            str(body.seed),
            "--out",
            str(target),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    if done.returncode != 0:
        raise HTTPException(500, "The generator failed; try another seed")
    audit.record(db, user.id, "dataset.generated", "dataset", target.name)
    return [_dataset(d) for d in catalog.sync_datasets(db, config)]


@router.get("/datasets/{dataset_id}/evidence")
def get_evidence(
    dataset_id: int,
    db: Db,
    config: Cfg,
    user: Me,
    source: str,
    ident: Annotated[str, Query(alias="id", max_length=60)],
) -> dict[str, Any]:
    dataset = get_or_404(db, Dataset, dataset_id)
    item = catalog.evidence_item(config, dataset, source, ident)
    if item is None:
        raise HTTPException(404, "No such item in this dataset")
    return item


# --- runs -----------------------------------------------------------------------------


@router.post("/runs", status_code=202)
def new_run(body: NewRun, request: Request, user: Me) -> dict[str, Any]:
    require(user, "admin", "analyst")
    with request.app.state.run_lock, request.app.state.sessions.begin() as db:
        dataset = get_or_404(db, Dataset, body.dataset_id)
        if not dataset.available:
            raise HTTPException(400, "That dataset is no longer on disk")
        config = readiness.app_config(db)
        if body.mode == "live":
            if not config.live_enabled:
                raise HTTPException(409, "Live filing is off. Turn it on under Manage")
            if dataset.id != config.active_dataset_id:
                raise HTTPException(409, "Live runs use the active dataset only")
        if db.scalar(select(Run.id).where(Run.status.in_(("queued", "running")))):
            raise HTTPException(409, "A run is already in progress")
        run = Run(dataset_id=dataset.id, mode=body.mode, requested_by=user.id)
        db.add(run)
        db.flush()
        audit.record(
            db, user.id, "run.started", "run", run.id,
            mode=body.mode, dataset=dataset.name,
        )  # fmt: skip
        run_id = run.id
    # Outside the transaction, so the worker sees the row.
    request.app.state.runner.submit(run_id)
    with request.app.state.sessions() as db:
        return _run(get_or_404(db, Run, run_id), _names(db))


@router.get("/runs")
def get_runs(
    db: Db,
    user: Me,
    dataset_id: int | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[dict[str, Any]]:
    query = select(Run).order_by(Run.id.desc()).limit(limit)
    if dataset_id is not None:
        query = query.where(Run.dataset_id == dataset_id)
    names = _names(db)
    return [_run(r, names) for r in db.scalars(query)]


@router.get("/runs/{run_id}")
def get_run(run_id: int, db: Db, user: Me) -> dict[str, Any]:
    run = get_or_404(db, Run, run_id)
    steps = db.scalars(
        select(RunStep).where(RunStep.run_id == run_id).order_by(RunStep.position)
    )
    return {
        **_run(run, _names(db)),
        "log": run.log,
        "settings_used": run.settings_used,
        "steps": [
            {
                "step_id": s.step_id,
                "block": s.block,
                "position": s.position,
                "status": s.status,
                "seconds": s.seconds,
                "model_calls": s.model_calls,
                "cost_usd": float(s.cost_usd),
                "input_tokens": s.input_tokens,
                "output_tokens": s.output_tokens,
                "reads": s.reads,
                "writes": s.writes,
                "notes": s.notes,
                "decisions": s.decisions,
                "decision_count": s.decision_count,
                "error": s.error,
            }
            for s in steps
        ],
    }


@router.get("/runs/{run_id}/findings")
def get_findings(
    run_id: int,
    db: Db,
    user: Me,
    route: str = "",
    finding: str = "",
    q: Annotated[str, Query(max_length=60)] = "",
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, Any]:
    get_or_404(db, Run, run_id)
    where = [RunFinding.run_id == run_id]
    if route:
        where.append(RunFinding.route == route)
    if finding:
        where.append(RunFinding.finding == finding)
    if q:
        where.append(
            or_(
                RunFinding.deduction_id.ilike(_like(q), escape="\\"),
                RunFinding.retailer_id.ilike(_like(q), escape="\\"),
            )
        )
    total = db.scalar(select(func.count()).select_from(RunFinding).where(*where)) or 0
    rows = db.scalars(
        select(RunFinding)
        .where(*where)
        .order_by(RunFinding.deduction_id)
        .limit(limit)
        .offset(offset)
    )
    return {"total": total, "items": [_finding(r) for r in rows]}


# --- cases and disputes ---------------------------------------------------------------


def _no_live_run(db: Session) -> None:
    """A live run is working from the ledger as it was when it started."""
    busy = select(Run.id).where(
        Run.mode == "live", Run.status.in_(("queued", "running"))
    )
    if db.scalar(busy):
        raise HTTPException(409, "A live run is in progress. Try again when it ends")


@router.get("/cases")
def get_cases(
    db: Db,
    user: Me,
    dataset_id: int,
    status: str = "open_all",
    exception: str = "",
    q: Annotated[str, Query(max_length=60)] = "",
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, Any]:
    where = [Case.dataset_id == dataset_id]
    if status == "open_all":
        where.append(Case.status.in_(OPEN_CASE_STATUSES))
    elif status:
        where.append(Case.status == status)
    if exception:
        where.append(Case.exception == exception)
    if q:
        where.append(
            or_(
                Case.deduction_id.ilike(_like(q), escape="\\"),
                Case.retailer_id.ilike(_like(q), escape="\\"),
            )
        )
    total = db.scalar(select(func.count()).select_from(Case).where(*where)) or 0
    names = _names(db)
    rows = db.scalars(
        select(Case)
        .where(*where)
        .order_by(Case.amount_deducted.desc(), Case.id)
        .limit(limit)
        .offset(offset)
    )
    counts = db.execute(
        select(Case.status, func.count())
        .where(Case.dataset_id == dataset_id)
        .group_by(Case.status)
    )
    reasons = db.scalars(
        select(Case.exception)
        .where(Case.dataset_id == dataset_id, Case.exception != "")
        .distinct()
    )
    return {
        "total": total,
        "items": [_case(r, names) for r in rows],
        "status_counts": {status_: n for status_, n in counts},
        "exceptions": sorted(reasons),
    }


def _case_detail(db: Session, case: Case, user: User) -> dict[str, Any]:
    names = _names(db)
    finding = db.get(RunFinding, case.finding_id)
    events = db.scalars(
        select(CaseEvent).where(CaseEvent.case_id == case.id).order_by(CaseEvent.id)
    )
    dispute = db.scalar(select(Dispute).where(Dispute.case_id == case.id))
    return {
        **_case(case, names),
        "detail": None if finding is None else _finding(finding),
        "actions": cases.allowed_actions(case, user),
        "dispute": None if dispute is None else _dispute(dispute, case, names),
        "history": [
            {
                "at": _time(e.at),
                "who": names.get(e.user_id or 0, "System"),
                "action": e.action,
                "from_status": e.from_status,
                "to_status": e.to_status,
                "note": e.note,
                "run_id": e.run_id,
            }
            for e in events
        ],
    }


@router.get("/cases/{case_id}")
def get_case(case_id: int, db: Db, user: Me) -> dict[str, Any]:
    return _case_detail(db, get_or_404(db, Case, case_id), user)


@router.post("/cases/{case_id}/actions")
def case_action(
    case_id: int, body: CaseAction, db: Db, config: Cfg, user: Me
) -> dict[str, Any]:
    _no_live_run(db)
    case = get_or_404(db, Case, case_id)
    stale = "Someone else changed this case. Reload it and try again"
    if case.version != body.version:
        raise HTTPException(409, stale)
    try:
        cases.act(
            db, config, case, user, body.action, note=body.note, amount=body.amount
        )
        db.flush()
    except cases.ActionError as exc:
        raise HTTPException(400, str(exc)) from exc
    except StaleDataError as exc:
        raise HTTPException(409, stale) from exc
    return _case_detail(db, case, user)


@router.get("/disputes")
def get_disputes(
    db: Db,
    user: Me,
    dataset_id: int,
    status: str = "",
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, Any]:
    where = [Case.dataset_id == dataset_id]
    if status:
        where.append(Dispute.status == status)
    join = select(Dispute, Case).join(Case, Case.id == Dispute.case_id)
    names = _names(db)
    rows = db.execute(
        join.where(*where).order_by(Dispute.id.desc()).limit(limit).offset(offset)
    )
    total = db.scalar(
        select(func.count())
        .select_from(Dispute)
        .join(Case, Case.id == Dispute.case_id)
        .where(*where)
    )
    return {
        "total": total or 0,
        "items": [_dispute(d, c, names) for d, c in rows],
        "totals": _ledger_totals(db, dataset_id),
    }


def _ledger_totals(db: Session, dataset_id: int) -> list[dict[str, Any]]:
    rows = db.execute(
        select(
            Dispute.status,
            func.count(),
            func.coalesce(func.sum(Dispute.amount), 0),
            func.coalesce(func.sum(Dispute.recovered_amount), 0),
        )
        .join(Case, Case.id == Dispute.case_id)
        .where(Case.dataset_id == dataset_id)
        .group_by(Dispute.status)
    )
    return [
        {"status": s, "count": n, "amount": float(a), "recovered": float(r)}
        for s, n, a, r in rows
    ]


@router.patch("/disputes/{dispute_id}")
def patch_dispute(
    dispute_id: int, body: DisputeUpdate, db: Db, user: Me
) -> dict[str, Any]:
    _no_live_run(db)
    dispute = get_or_404(db, Dispute, dispute_id)
    try:
        cases.set_dispute_status(
            db,
            dispute,
            user,
            body.status,
            recovered=body.recovered_amount,
            note=body.note,
        )
    except cases.ActionError as exc:
        raise HTTPException(400, str(exc)) from exc
    db.flush()
    return _dispute(dispute, get_or_404(db, Case, dispute.case_id), _names(db))


@router.get("/disputes/{dispute_id}/pack")
def get_pack(dispute_id: int, db: Db, user: Me) -> dict[str, str]:
    dispute = get_or_404(db, Dispute, dispute_id)
    return {"file": dispute.pack_file, "text": dispute.pack_text}


# --- report, scorecard, history -------------------------------------------------------


@router.get("/report")
def get_report(
    db: Db, user: Me, dataset_id: int, run_id: int | None = None
) -> dict[str, Any]:
    good = select(Run).where(Run.dataset_id == dataset_id, Run.status == "ok")
    history = list(db.scalars(good.order_by(Run.id.desc()).limit(12)))
    chosen = history[0] if history else None
    if run_id is not None:
        chosen = get_or_404(db, Run, run_id)
        if chosen.dataset_id != dataset_id:
            raise HTTPException(404, "Not found")
    names = _names(db)
    open_cases = db.scalar(
        select(func.count())
        .select_from(Case)
        .where(Case.dataset_id == dataset_id, Case.status.in_(OPEN_CASE_STATUSES))
    )
    return {
        "run": None if chosen is None else _run(chosen, names),
        "trend": [_run(r, names) for r in reversed(history)],
        "ledger": _ledger_totals(db, dataset_id),
        "open_cases": open_cases or 0,
    }


@router.get("/scorecard")
def get_scorecard(config: Cfg, user: Me) -> dict[str, Any]:
    """What the last `make eval` wrote. The app never reads an answer key itself."""
    path = config.scorecard_path
    if not path.is_file():
        return {"available": False, "text": "", "pass_test": [], "data": ""}
    text = path.read_text(encoding="utf-8")
    lines: list[dict[str, str]] = []
    section = re.search(r"## Pass test\n(.*?)(?:\n## |\Z)", text, re.DOTALL)
    for row in section.group(1).splitlines() if section else []:
        cells = [c.strip() for c in row.strip().strip("|").split("|")]
        if len(cells) == 4 and cells[3] in ("PASS", "FAIL"):
            lines.append(
                dict(zip(("line", "value", "need", "result"), cells, strict=True))
            )
    data = re.search(r"- Data: `([^`]*)`", text)
    when = re.search(r"- Generated: (.*)", text)
    return {
        "available": True,
        "text": text,
        "pass_test": lines,
        "data": data.group(1) if data else "",
        "generated": when.group(1) if when else "",
    }


@router.get("/audit")
def get_audit(
    db: Db,
    user: Me,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, Any]:
    require(user, "admin", "analyst")
    query = select(AuditEntry)
    if user.role != "admin":  # sign-ins and user changes are for administrators
        query = query.where(AuditEntry.entity != "user")
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    names = _names(db)
    rows = db.scalars(query.order_by(AuditEntry.id.desc()).limit(limit).offset(offset))
    return {
        "total": total or 0,
        "items": [
            {
                "id": a.id,
                "at": _time(a.at),
                "who": names.get(a.user_id or 0, "System"),
                "action": a.action,
                "entity": a.entity,
                "entity_id": a.entity_id,
                "detail": a.detail,
            }
            for a in rows
        ],
    }


@router.get("/notices")
def get_notices(db: Db, user: Me) -> list[dict[str, str]]:
    config = readiness.app_config(db)
    notices = []
    open_cases = db.scalar(
        select(func.count())
        .select_from(Case)
        .where(
            Case.dataset_id == config.active_dataset_id,
            Case.status.in_(OPEN_CASE_STATUSES),
        )
    )
    if open_cases:
        notices.append(
            {
                "id": f"cases-{open_cases}",
                "tone": "warning",
                "title": f"{open_cases} cases wait for an analyst",
                "text": "Open Cases to work through them.",
            }
        )
    for run in db.scalars(select(Run).order_by(Run.id.desc()).limit(3)):
        if run.status in ("queued", "running"):
            continue
        ok = run.status == "ok"
        notices.append(
            {
                "id": f"run-{run.id}",
                "tone": "success" if ok else "danger",
                "title": f"{run.mode.title()} run {run.id} {'finished' if ok else 'failed'}",
                "text": (run.errors[0] if run.errors else "")
                or f"{run.summary.get('deductions', 0)} deductions checked.",
            }
        )
    return notices


# --- users ----------------------------------------------------------------------------


@router.get("/users")
def get_users(db: Db, user: Me) -> list[dict[str, Any]]:
    require(user, "admin")
    return [_user(u) for u in db.scalars(select(User).order_by(User.email))]


@router.post("/users", status_code=201)
def new_user(body: NewUser, db: Db, user: Me) -> dict[str, Any]:
    require(user, "admin")
    email = body.email.strip().lower()
    if body.role not in ROLES:
        raise HTTPException(400, "Unknown role")
    if db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(409, "That email already has an account")
    try:
        hashed = security.hash_password(body.password)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    row = User(email=email, name=body.name, role=body.role, password_hash=hashed)
    db.add(row)
    db.flush()
    audit.record(db, user.id, "user.created", "user", row.id, role=row.role)
    return _user(row)


@router.patch("/users/{user_id}")
def patch_user(user_id: int, body: UserUpdate, db: Db, user: Me) -> dict[str, Any]:
    require(user, "admin")
    row = get_or_404(db, User, user_id)
    if row.id == user.id and (body.active is False or body.role not in (None, "admin")):
        raise HTTPException(400, "You cannot remove your own administrator access")
    if body.role is not None:
        if body.role not in ROLES:
            raise HTTPException(400, "Unknown role")
        row.role = body.role
    if body.active is not None:
        row.active = body.active
    if body.password is not None:
        try:
            row.password_hash = security.hash_password(body.password)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
    security.end_user_sessions(db, row.id)
    audit.record(
        db, user.id, "user.updated", "user", row.id,
        role=row.role, active=row.active, password_reset=body.password is not None,
    )  # fmt: skip
    return _user(row)
