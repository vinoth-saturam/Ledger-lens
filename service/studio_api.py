"""The routes the Studio uses: its workspace, its use case and its test runs.

Saving the use case is also how its life moves. A stage the browser asks for (sandbox,
live, paused, switched off) is carried out here or refused with the reason written into
the use case's history; the browser always takes back what really happened.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from contract.model import ModelError
from service import audit, catalog, draft, readiness, studio, studio_state
from service.api import Body, Cfg, Db, Me, _user, require
from service.config import Config
from service.models import AppConfig, Dataset, Run, SettingOverride, User

router = APIRouter(prefix="/api/studio")
logger = logging.getLogger("shelfguard.studio")
MAX_SPEC_BYTES = 400_000
MAX_SANDBOX = 6


class SaveSpec(Body):
    spec: dict[str, Any] | None
    version: int


class DraftRequest(Body):
    text: str = Field(min_length=1, max_length=2000)
    kind: str | None = Field(default=None, max_length=30)
    kinds: list[draft.KindSpec] = Field(min_length=1, max_length=4)


# --- drafting a use case --------------------------------------------------------------


@router.post("/draft")
def draft_use_case(body: DraftRequest, request: Request, user: Me) -> dict[str, Any]:
    """The New use case screen's "Draft it". With no usable model the reply says why,
    and the screen drafts with its own simple rules instead."""
    require(user, "admin", "analyst")
    throttle = request.app.state.drafts
    if throttle.blocked(str(user.id)):
        return {"source": "rules", "reason": "too many drafts in a few minutes"}
    throttle.failed(str(user.id))  # every call counts, to bound the spend
    try:
        model = request.app.state.make_model()
        if model is None:
            return {"source": "rules", "reason": "no model is configured"}
        result = draft.draft(model, body.text, body.kind, body.kinds)
    except ModelError as exc:
        logger.warning("draft failed: %s", exc)
        return {"source": "rules", "reason": "the model could not be reached"}
    with request.app.state.sessions.begin() as db:
        audit.record(
            db, user.id, "usecase.drafted", "usecase", 1,
            model=result.pop("model"), cost_usd=result.pop("cost_usd"),
        )  # fmt: skip
    return {"source": "model", **result}


# --- reading --------------------------------------------------------------------------


@router.get("/workspace")
def workspace(db: Db, user: Me, config: Cfg) -> dict[str, Any]:
    app = readiness.app_config(db)
    return {
        "user": _user(user),
        "catalog": studio.studio_catalog(db, config),
        "spec": app.studio,
        "version": app.studio_version,
        **_activity(db, config),
    }


@router.get("/activity")
def activity(db: Db, user: Me, config: Cfg) -> dict[str, Any]:
    app = readiness.app_config(db)
    return {"spec": app.studio, "version": app.studio_version, **_activity(db, config)}


def _activity(db: Session, config: Config) -> dict[str, Any]:
    return {
        "testRuns": studio.test_runs(db),
        "sandboxRuns": studio.scheduled_runs(db, "sandbox"),
        "liveRuns": studio.scheduled_runs(db, "live"),
        "report": studio.report(db, config),
        "notices": studio.notices(db, config),
    }


# --- runs -----------------------------------------------------------------------------


def _busy(db: Session) -> bool:
    waiting = select(Run.id).where(Run.status.in_(("queued", "running")))
    return db.scalar(waiting) is not None


def _new_run(db: Session, dataset_id: int, mode: str, user_id: int | None) -> int:
    run = Run(dataset_id=dataset_id, mode=mode, requested_by=user_id)
    db.add(run)
    db.flush()
    audit.record(db, user_id, "run.started", "run", run.id, mode=mode)
    return run.id


def _active(db: Session) -> Dataset:
    app = readiness.app_config(db)
    dataset = db.get(Dataset, app.active_dataset_id) if app.active_dataset_id else None
    if dataset is None or not dataset.available:
        raise HTTPException(400, "There is no dataset. Run `make data`, then restart")
    return dataset


@router.post("/test-run", status_code=202)
def test_run(request: Request, user: Me, config: Cfg) -> dict[str, Any]:
    require(user, "admin", "analyst")
    with request.app.state.run_lock, request.app.state.sessions.begin() as db:
        app = readiness.app_config(db)
        spec = app.studio or {}
        problems = (
            studio.graph_problems(config, spec.get("graph"))
            if spec.get("graph")
            else []
        )
        if problems:
            raise HTTPException(409, f"The flow can't run: {problems[0]}")
        if _busy(db):
            raise HTTPException(409, "A run is already in progress")
        run_id = _new_run(db, _active(db).id, "test", user.id)
    request.app.state.runner.submit(run_id)
    return {"runId": run_id}


def _live_jobs(db: Session, user_id: int | None) -> tuple[int | None, int]:
    """A live run, with a dry run first unless today's set-up already passed one."""
    dataset = _active(db)
    app = readiness.app_config(db)
    passed = readiness._last_test(db, app, catalog.overrides(db))
    check = None if passed else _new_run(db, dataset.id, "test", user_id)
    return check, _new_run(db, dataset.id, "live", user_id)


def _submit_live(request_app: Any, jobs: tuple[int | None, int]) -> None:
    check, live = jobs
    if check is None:
        request_app.state.runner.submit(live)
    else:
        request_app.state.runner.submit_gated(check, live)


def run_due(request_app: Any, now: dt.datetime | None = None) -> bool:
    """Start the scheduled live run if one is due. Called by the service's clock."""
    now = now or dt.datetime.now().astimezone()
    with request_app.state.run_lock, request_app.state.sessions.begin() as db:
        app = readiness.app_config(db)
        spec = app.studio or {}
        if not app.live_enabled or spec.get("paused") or _busy(db):
            return False
        slot = studio.due_slot(studio.schedule_of(spec.get("graph")), now)
        if slot is None:
            return False
        last = db.scalars(
            select(Run).where(Run.mode == "live").order_by(Run.id.desc()).limit(1)
        ).first()
        since = studio.millis(last.created_at) if last else spec.get("liveAt", 0)
        if since >= int(slot.timestamp() * 1000):
            return False
        jobs = _live_jobs(db, None)
    _submit_live(request_app, jobs)
    return True


# --- saving the use case --------------------------------------------------------------


def _apply_settings(
    db: Session, config: Config, user: User, graph: dict[str, Any] | None
) -> list[str]:
    """The settings on the canvas become the pipeline's overrides. Admins only."""
    if user.role != "admin" or not graph:
        return []
    wanted, problems = studio.graph_settings(config, graph)
    if problems:
        return problems
    if wanted == catalog.overrides(db):
        return []
    db.execute(delete(SettingOverride))
    for step_id, values in wanted.items():
        for key, value in values.items():
            db.add(
                SettingOverride(
                    step_id=step_id, key=key, value=value, updated_by=user.id
                )
            )
    db.flush()
    audit.record(db, user.id, "settings.changed", "usecase", 1, settings=wanted)
    return []


def _move(
    db: Session,
    config: Config,
    app: AppConfig,
    user: User,
    spec: dict[str, Any],
    asked: dict[str, Any],
    problems: list[str],
) -> tuple[list[int], tuple[int | None, int] | None]:
    """Carry out the stage the browser asked for. Returns the runs to start."""
    now = studio_state.now_ms()
    stage = spec.get("stage", "draft")
    want = asked.get("stage", "draft")
    log = studio_state.log
    problems = [*problems, *studio.graph_problems(config, spec.get("graph"))]

    if want != stage:
        if want == "draft":
            if stage == "live" and user.role != "admin":
                log(spec, "Switching off was refused: only an admin can")
                return [], None
            spec.update(stage="draft", paused=False)
            spec.pop("liveAt", None)
            spec.pop("sandboxAt", None)
            app.live_enabled = False
            log(spec, "Switched off: back to a draft")
            audit.record(db, user.id, "live.off", "usecase", 1)
            return [], None
        label = "Sandbox" if want == "sandbox" else "Go live"
        if want == "live" and user.role != "admin":
            problems.insert(0, "only an admin can go live")
        if want == "live" and not str(spec.get("owner", "")).strip():
            problems.insert(0, "the use case has no owner")
        if _busy(db):
            problems.insert(0, "a run is in progress, try again when it ends")
        if problems:
            log(spec, f"{label} refused: {problems[0]}")
            return [], None
        if want == "sandbox":
            datasets = [
                d
                for d in db.scalars(select(Dataset).order_by(Dataset.name))
                if d.available
            ][:MAX_SANDBOX]
            spec.update(stage="sandbox", sandboxAt=now, paused=False)
            log(
                spec, f"Promoted to the sandbox: dry runs on {len(datasets)} dataset(s)"
            )
            return [_new_run(db, d.id, "sandbox", user.id) for d in datasets], None
        if want == "live":
            spec.update(stage="live", liveAt=now, paused=False)
            app.live_enabled = True
            log(spec, "Went live")
            audit.record(db, user.id, "live.on", "usecase", 1)
            return [], _live_jobs(db, user.id)
        return [], None

    paused = bool(asked.get("paused", False))
    if stage == "live" and paused != bool(spec.get("paused", False)):
        if user.role != "admin":
            log(spec, "Pausing was refused: only an admin can")
            return [], None
        spec["paused"] = paused
        app.live_enabled = not paused
        log(spec, "Paused" if paused else "Resumed")
        audit.record(
            db, user.id, "live.paused" if paused else "live.resumed", "usecase", 1
        )
    return [], None


@router.put("/spec")
def save_spec(
    body: SaveSpec, request: Request, user: Me, config: Cfg
) -> dict[str, Any]:
    require(user, "admin", "analyst")
    if body.spec is not None and len(json.dumps(body.spec)) > MAX_SPEC_BYTES:
        raise HTTPException(413, "The use case is too large")
    runs: list[int] = []
    live: tuple[int | None, int] | None = None
    with request.app.state.run_lock, request.app.state.sessions.begin() as db:
        app = readiness.app_config(db)
        if body.version != app.studio_version:
            raise HTTPException(409, "Someone else changed the use case. Reloading it")
        stored = app.studio
        asked = body.spec
        if asked is None:
            return {"spec": stored, "version": app.studio_version, "problems": []}
        spec = {k: v for k, v in asked.items() if k not in studio_state.SERVER_KEYS}
        same = stored is not None and stored.get("createdAt") == asked.get("createdAt")
        if stored is not None:
            if not same and stored.get("stage") == "live" and user.role != "admin":
                raise HTTPException(403, "Only an admin can replace a live use case")
            if same:
                spec.update(
                    {k: stored[k] for k in studio_state.SERVER_KEYS if k in stored}
                )
            else:
                app.live_enabled = False
        problems = _apply_settings(db, config, user, spec.get("graph"))
        runs, live = _move(db, config, app, user, spec, asked, problems)
        app.studio = spec
        app.studio_version += 1
        app.name = str(spec.get("title") or app.name)[:160]
        app.owner = str(spec.get("owner", ""))[:160]
        app.setup_done = True
        reply = {"spec": spec, "version": app.studio_version, "problems": problems}
    for run_id in runs:
        request.app.state.runner.submit(run_id)
    if live is not None:
        _submit_live(request.app, live)
    if runs or live is not None:
        # In background mode the runs are only queued; otherwise they have finished.
        with request.app.state.sessions() as db:
            app = readiness.app_config(db)
            reply.update(spec=app.studio, version=app.studio_version)
    return reply
