"""The routes the Studio uses: its workspace, its use cases and their runs.

Saving the use case is also how its life moves. A stage the browser asks for (sandbox,
live, paused, switched off) is carried out here or refused with the reason written into
the use case's history; the browser always takes back what really happened.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import re
import shutil
import uuid
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from contract.model import ModelError
from service import (
    assistant,
    audit,
    canvas_flow,
    catalog,
    draft,
    notify,
    quality,
    readiness,
    reports,
    studio,
    studio_state,
    upload_data,
)
from service.api import Body, Cfg, Db, Me, _user, require
from service.config import Config
from service.models import BusinessArea, Dataset, Run, SubjectArea, UseCase, User

router = APIRouter(prefix="/api/studio")
logger = logging.getLogger("shelfguard.studio")
MAX_SPEC_BYTES = 400_000
MAX_SANDBOX = 6


@router.get("/upload/requirements")
def upload_requirements(user: Me) -> dict[str, Any]:
    return upload_data.requirements()


@router.post("/upload", status_code=201)
def start_upload(config: Cfg, user: Me) -> dict[str, str]:
    require(user, "admin")
    upload_id = uuid.uuid4().hex
    upload_data.draft_dir(config, upload_id).mkdir(parents=True)
    return {"id": upload_id}


@router.put("/upload/{upload_id}/file")
async def upload_file(
    upload_id: str, path: str, request: Request, config: Cfg, user: Me
) -> dict[str, Any]:
    require(user, "admin")
    try:
        target = upload_data.file_path(config, upload_id, path)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    if not upload_data.draft_dir(config, upload_id).is_dir():
        raise HTTPException(404, "No such upload")
    target.parent.mkdir(parents=True, exist_ok=True)
    size = 0
    try:
        with target.open("wb") as handle:
            async for chunk in request.stream():
                size += len(chunk)
                if size > upload_data.MAX_FILE:
                    raise HTTPException(413, f"{path} is too large")
                handle.write(chunk)
    except Exception:
        target.unlink(missing_ok=True)
        raise
    return {"path": path, "bytes": size}


@router.delete("/upload/{upload_id}")
def discard_upload(upload_id: str, config: Cfg, user: Me) -> dict[str, bool]:
    require(user, "admin")
    try:
        folder = upload_data.draft_dir(config, upload_id)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    if folder.is_dir():
        shutil.rmtree(folder)
    return {"ok": True}


@router.post("/upload/{upload_id}/finish")
def finish_upload(
    upload_id: str, request: Request, user: Me, config: Cfg
) -> dict[str, Any]:
    require(user, "admin")
    try:
        draft = upload_data.draft_dir(config, upload_id)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    if not draft.is_dir():
        raise HTTPException(404, "No such upload")
    try:
        checked = upload_data.check(draft)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    target = config.data_root / f"import_{upload_id}"
    with request.app.state.run_lock, request.app.state.sessions.begin() as db:
        draft.rename(target)
        try:
            dataset = next(
                d for d in catalog.sync_datasets(db, config) if d.name == target.name
            )
            audit.record(db, user.id, "dataset.uploaded", "dataset", target.name)
            return {
                "dataset": {
                    "id": dataset.id,
                    "name": dataset.name,
                    "rows": dataset.row_counts,
                },
                **checked,
            }
        except Exception:
            target.rename(draft)
            raise


@router.get("/upload/datasets/{dataset_id}")
def uploaded_dataset(dataset_id: int, db: Db, user: Me, config: Cfg) -> dict[str, Any]:
    dataset = db.get(Dataset, dataset_id)
    if (
        dataset is None
        or not dataset.available
        or not dataset.name.startswith("import_")
    ):
        raise HTTPException(404, "No such uploaded dataset")
    files = list((catalog.dataset_dir(config, dataset) / "agreements").glob("*.md"))
    originals = sum(1 for path in files if re.fullmatch(r"A\d{3}\.md", path.name))
    return {
        "dataset": {"id": dataset.id, "name": dataset.name, "rows": dataset.row_counts},
        "asOf": dataset.as_of_date,
        "agreements": len(files),
        "originals": originals,
        "amendments": len(files) - originals,
    }


@router.post("/datasets/{dataset_id}/quality")
def check_dataset(dataset_id: int, db: Db, user: Me, config: Cfg) -> dict[str, Any]:
    """Check a dataset before a run uses it and keep the result. It reads the files and changes none of them."""
    require(user, "admin", "analyst")
    dataset = db.get(Dataset, dataset_id)
    if dataset is None or not dataset.available:
        raise HTTPException(404, "No such dataset")
    found = quality.examine(catalog.dataset_dir(config, dataset))
    dataset.quality = found
    audit.record(
        db, user.id, "dataset.checked", "dataset", dataset.name,
        verdict=found["verdict"]["status"],
    )  # fmt: skip
    return found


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
            input_tokens=result.get("input_tokens", 0), output_tokens=result.get("output_tokens", 0),
        )  # fmt: skip
    return {"source": "model", **result}


@router.post("/assistant/ask")
def assistant_ask(
    body: assistant.AskRequest, request: Request, user: Me
) -> dict[str, Any]:
    """The Assistant's answer, written by the model from the page and the documents it is given.
    With no usable model the reply says why, and the screen answers from its own guides instead.
    Any signed-in role may ask: it reads and explains, and changes nothing."""
    throttle = request.app.state.assistant
    if throttle.blocked(str(user.id)):
        return {"source": "none", "reason": "too many questions in a few minutes"}
    throttle.failed(str(user.id))  # every call counts, to bound the spend
    try:
        model = request.app.state.make_model()
        if model is None:
            return {"source": "none", "reason": "no model is configured"}
        result = assistant.ask(model, body)
    except ModelError as exc:
        logger.warning("assistant failed: %s", exc)
        return {"source": "none", "reason": "the model could not be reached"}
    with request.app.state.sessions.begin() as db:
        audit.record(
            db, user.id, "assistant.asked", "assistant", 1,
            model=result["model"], cost_usd=result["cost_usd"], page=body.page.where,
            input_tokens=result.get("input_tokens", 0), output_tokens=result.get("output_tokens", 0),
        )  # fmt: skip
    return {"source": "model", **result}


# --- reading --------------------------------------------------------------------------


def _find(db: Session, use_case_id: int | None) -> UseCase | None:
    """The use case asked for, or the one worked on last."""
    if use_case_id is not None:
        found = db.get(UseCase, use_case_id)
        if found is not None:
            return found
    latest = select(UseCase).order_by(UseCase.updated_at.desc(), UseCase.id.desc())
    return db.scalars(latest.limit(1)).first()


def _need(db: Session, use_case_id: int | None) -> UseCase:
    found = _find(db, use_case_id)
    if found is None or (use_case_id is not None and found.id != use_case_id):
        raise HTTPException(404, "There is no such use case. Set one up first")
    return found


def _spec(use_case: UseCase | None, config: Config | None = None) -> dict[str, Any]:
    if use_case is None:
        return {"spec": None, "version": 0}
    spec = {**use_case.spec, "id": use_case.id}
    if config is not None and spec.get("graph"):
        # A canvas drawn before a step or one of its prerequisites existed is shown with the card.
        # The insight and recommendation cards are added once: after its first save a card taken
        # off stays off (the library offers them again)
        spec["graph"] = studio.canvas_of(config, spec)
    if config is not None and spec.get("subjectGraphs"):
        # The canvases kept for the other Subject Areas get the recommendations card the same way
        offered = bool(spec.get("recommendationsOffered"))
        spec["subjectGraphs"] = {
            key: studio.with_recommendations(config, graph, offered)
            for key, graph in spec["subjectGraphs"].items()
        }
    return {"spec": spec, "version": use_case.version}


def _activity(db: Session, config: Config, use_case: UseCase | None) -> dict[str, Any]:
    ident = use_case.id if use_case else None
    report = studio.report(db, config, ident)
    return {
        **_spec(use_case, config),
        "testRuns": studio.test_runs(db, ident),
        "sandboxRuns": studio.scheduled_runs(db, ident, "sandbox"),
        "liveRuns": studio.scheduled_runs(db, ident, "live"),
        "report": report,
        "notices": studio.notices(db, config, use_case, report),
        "latest": studio.latest_run(db, ident),
        "useCases": studio.use_case_list(db),
        "dataset": studio.dataset_info(db, ident),
    }


@router.get("/workspace")
def workspace(
    db: Db, user: Me, config: Cfg, useCase: int | None = None
) -> dict[str, Any]:
    use_case = _find(db, useCase)
    return {
        "user": _user(user),
        "catalog": studio.studio_catalog(db, config, use_case.id if use_case else None),
        **_activity(db, config, use_case),
    }


@router.get("/activity")
def activity(
    db: Db, user: Me, config: Cfg, useCase: int | None = None
) -> dict[str, Any]:
    return _activity(db, config, _find(db, useCase))


@router.get("/steps/{step_id}")
def step_detail(step_id: str, db: Db, user: Me, useCase: int) -> dict[str, Any]:
    return {"detail": studio.step_detail(db, useCase, step_id)}


@router.get("/tables/{name}")
def table(name: str, db: Db, user: Me, config: Cfg) -> dict[str, Any]:
    preview = studio.table_preview(db, config, name)
    if preview is None:
        raise HTTPException(404, "No such table in the active dataset")
    return preview


def _current(db: Session, use_case_id: int | None) -> int | None:
    """The use case asked for, or the one worked on last, as the other screens do."""
    found = _find(db, use_case_id)
    return found.id if found else None


# The step each report reads: a run offers the report only when its canvas took that step
REPORT_STEP = {
    "retailers": "match",
    "queue": "route",
    "ledger": "file",
    "compliance": "kpis",
    "agreements": "agreements",
    "sales": "kpis",
    "forecast": "forecast",
    "roi": "roi",
    "reorder": "reorder",
    "opportunities": "opportunities",
    # The statement's own report: the run's results and the checks behind the pass test
    "results": "route",
    "validation": "verify",
}
STATEMENT_REPORTS = ("results", "validation")


def _custom_subject(db: Session, spec: dict[str, Any]) -> tuple[str, str] | None:
    """(name, the subject area it was copied from or "") of the Subject Area a canvas belongs to
    when a person made it, else None."""
    subject = (spec.get("subjects") or [None])[0]
    row = db.execute(
        select(SubjectArea.name, SubjectArea.copied_from)
        .join(BusinessArea)
        .where(
            BusinessArea.key == spec.get("area"),
            SubjectArea.key == subject,
            SubjectArea.builtin.is_(False),
        )
    ).first()
    return None if row is None else (row[0], row[1] or "")


def _custom_subject_name(db: Session, spec: dict[str, Any]) -> str | None:
    found = _custom_subject(db, spec)
    return None if found is None else found[0]


def _own_title(subject: str | None, title: str) -> str:
    """A report copied into a made Subject Area is named after it: 'Cold chain - Promotion ROI'."""
    return title if subject is None else f"{subject} - {title}"


def _titled(db: Session, ident: int | None, found: dict[str, Any]) -> dict[str, Any]:
    use_case = db.get(UseCase, ident) if ident else None
    name = _custom_subject_name(db, use_case.spec) if use_case else None
    return (
        found if name is None else {**found, "title": _own_title(name, found["title"])}
    )


@router.get("/reports/available")
def available_reports(
    db: Db, user: Me, config: Cfg, useCase: int | None = None
) -> dict[str, Any]:
    """Reports with rows from this canvas's selected dataset and completed run."""
    ident = _current(db, useCase)
    use_case = db.get(UseCase, ident) if ident else None
    spec = use_case.spec if use_case else {}
    made = _custom_subject(db, spec)
    custom_name = made[0] if made else None
    copied_from = made[1] if made else ""
    dataset = studio.dataset_for_use_case(db, ident)
    run = studio.latest_good_run(db, dataset.id, ident) if dataset else None
    if run is None:
        return {"reports": []}
    plan = set((run.progress or {}).get("plan", []))
    # A made Subject Area whose canvas holds every step of ShelfGuard Report is a copy of it: it shows
    # ShelfGuard Report's own reports (Results, Validation), from its own run. Any other made Subject
    # Area copies the reports of the blocks it holds.
    statement_copy = custom_name is not None and set(studio.STATEMENT_STEPS) <= plan
    source = studio.SUBJECT_REPORTS.get(copied_from)
    available = []
    for name in reports.REPORTS:
        step = REPORT_STEP.get(name)
        if step not in plan:
            continue
        if source is not None:  # copied from a subject area: exactly that one's reports
            if name not in source:
                continue
        elif custom_name is not None:
            if name in STATEMENT_REPORTS:
                if not statement_copy:
                    continue
            elif step in studio.MADE_STARTER or (
                statement_copy and step in studio.STATEMENT_STEPS
            ):
                continue  # the starter's, or one ShelfGuard Report itself does not show
        found = reports.build(db, config, name, ident)
        if found and any(section.get("rows") for section in found["sections"]):
            title = _own_title(custom_name, found["title"])
            available.append({"id": name, "title": title})
    return {"reports": available}


@router.get("/reports/{name}.csv")
def report_csv(
    name: str,
    db: Db,
    user: Me,
    config: Cfg,
    useCase: int | None = None,
    section: str | None = None,
) -> Response:
    found = reports.build(db, config, name, _current(db, useCase))
    if found is None:
        raise HTTPException(404, "No such report")
    text = reports.as_csv(_titled(db, _current(db, useCase), found), section)
    if text is None:
        raise HTTPException(404, "This report has nothing to export yet")
    part = f"-{section}" if section and section != name else ""
    return Response(
        text,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}{part}.csv"'},
    )


@router.get("/reports/{name}")
def client_report(
    name: str, db: Db, user: Me, config: Cfg, useCase: int | None = None
) -> dict[str, Any]:
    found = reports.build(db, config, name, _current(db, useCase))
    if found is None:
        raise HTTPException(404, "No such report")
    return _titled(db, _current(db, useCase), found)


@router.get("/reports/{name}/detail")
def report_detail(
    name: str,
    db: Db,
    user: Me,
    config: Cfg,
    key: str,
    useCase: int | None = None,
) -> dict[str, Any]:
    found = reports.detail(db, config, name, key, _current(db, useCase))
    if found is None:
        raise HTTPException(404, "Nothing behind that row")
    return found


@router.get("/monitor")
def monitor(db: Db, user: Me) -> dict[str, Any]:
    return studio.monitor(db, with_audit=user.role == "admin")


@router.get("/configure")
def configure(db: Db, user: Me, config: Cfg) -> dict[str, Any]:
    return studio.configure(db, config, is_admin=user.role == "admin")


class ActiveDataset(Body):
    id: int


@router.put("/dataset")
def set_dataset(body: ActiveDataset, request: Request, user: Me) -> dict[str, bool]:
    require(user, "admin")
    with request.app.state.run_lock, request.app.state.sessions.begin() as db:
        dataset = db.get(Dataset, body.id)
        if dataset is None or not dataset.available:
            raise HTTPException(404, "No such dataset")
        app = readiness.app_config(db)
        if app.live_enabled:
            raise HTTPException(409, "Pause or switch off the live use case first")
        if _busy(db):
            raise HTTPException(409, "A run is in progress")
        app.active_dataset_id = dataset.id
        audit.record(db, user.id, "dataset.chosen", "dataset", dataset.name)
    return {"ok": True}


@router.post("/notify-test")
def notify_test(
    request: Request, user: Me, config: Cfg, useCase: int
) -> dict[str, Any]:
    """Send (or write) one test message to the Trigger step's recipients."""
    require(user, "admin", "analyst")
    throttle = request.app.state.mails
    if throttle.blocked(str(user.id)):
        raise HTTPException(429, "Too many test emails. Wait a few minutes")
    throttle.failed(str(user.id))  # every call counts
    with request.app.state.sessions.begin() as db:
        use_case = _need(db, useCase)
        to, _ = notify.settings_of(use_case.spec)
        if not to:
            raise HTTPException(409, "Add an address under 'Email these people' first")
        note = notify.deliver(
            db, config, to, "ShelfGuard test notification",
            f"{use_case.name}\n\nThis is a test. {user.name} asked for it in the Studio.\n",
            name="test", use_case_id=use_case.id,
        )  # fmt: skip
        audit.record(db, user.id, "notification.tested", "usecase", use_case.id)
        return {"status": note.status, "detail": note.detail, "file": note.file}


# --- runs -----------------------------------------------------------------------------


def _busy(db: Session) -> bool:
    waiting = select(Run.id).where(Run.status.in_(("queued", "running")))
    return db.scalar(waiting) is not None


def _new_run(
    db: Session,
    use_case: UseCase,
    dataset_id: int,
    mode: str,
    user_id: int | None,
    until: str = "",
) -> int:
    run = Run(
        use_case_id=use_case.id,
        dataset_id=dataset_id,
        mode=mode,
        requested_by=user_id,
        until_step=until,
        progress={
            "area": use_case.spec.get("area"),
            "subject": (use_case.spec.get("subjects") or [None])[0],
            "canvasSignature": studio.canvas_signature(use_case.spec.get("graph")),
        },
    )
    db.add(run)
    db.flush()
    audit.record(
        db, user_id, "run.started", "run", run.id, mode=mode, usecase=use_case.id
    )
    return run.id


def _active(db: Session) -> Dataset:
    app = readiness.app_config(db)
    dataset = db.get(Dataset, app.active_dataset_id) if app.active_dataset_id else None
    if dataset is None or not dataset.available:
        raise HTTPException(400, "There is no dataset. Run `make data`, then restart")
    return dataset


def _canvas_dataset(db: Session, graph: dict[str, Any] | None) -> Dataset:
    """A connected Upload file card chooses this canvas's data; otherwise use local active data."""
    try:
        dataset_id = canvas_flow.upload_dataset_id(graph)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    if dataset_id is None:
        return _active(db)
    dataset = db.get(Dataset, dataset_id)
    if (
        dataset is None
        or not dataset.available
        or not dataset.name.startswith("import_")
    ):
        raise HTTPException(
            409, "The connected Upload file dataset is unavailable. Upload it again"
        )
    return dataset


@router.post("/test-run", status_code=202)
def test_run(
    request: Request,
    user: Me,
    config: Cfg,
    useCase: int | None = None,
    until: str = "",
) -> dict[str, Any]:
    """A dry run of the whole pipeline, or of the steps up to `until`."""
    require(user, "admin", "analyst")
    steps = studio.all_step_ids(config)
    if until and until not in steps:
        raise HTTPException(404, "That step is not part of the pipeline")
    with request.app.state.run_lock, request.app.state.sessions.begin() as db:
        use_case = _need(db, useCase)
        graph = studio.canvas_of(config, use_case.spec)
        problems = studio.graph_problems(config, graph, full=False) if graph else []
        if until and graph and not problems:
            try:
                reached = canvas_flow.flow_steps(
                    [{"id": s} for s in steps], graph, until=until
                )
            except ValueError as exc:
                problems = [str(exc)]
            else:
                if until not in {s["id"] for s in reached}:
                    problems = [
                        "this step is not connected to the flow from the trigger"
                    ]
        if problems:
            raise HTTPException(409, f"The flow can't run: {problems[0]}")
        if _busy(db):
            raise HTTPException(409, "A run is already in progress")
        mode = "step" if until else "test"
        run_id = _new_run(
            db, use_case, _canvas_dataset(db, graph).id, mode, user.id, until
        )
    request.app.state.runner.submit(run_id)
    return {"runId": run_id}


def _live_jobs(
    db: Session, use_case: UseCase, user_id: int | None
) -> tuple[int | None, int]:
    """A live run, with a dry run first unless today's set-up already passed one."""
    dataset = _canvas_dataset(db, use_case.spec.get("graph"))
    app = readiness.app_config(db)
    passed = readiness._last_test(db, app, use_case.settings, use_case.id, dataset.id)
    check = None if passed else _new_run(db, use_case, dataset.id, "test", user_id)
    return check, _new_run(db, use_case, dataset.id, "live", user_id)


def _submit_live(request_app: Any, jobs: tuple[int | None, int]) -> None:
    check, live = jobs
    if check is None:
        request_app.state.runner.submit(live)
    else:
        request_app.state.runner.submit_gated(check, live)


@router.post("/live-run", status_code=202)
def live_run(request: Request, user: Me, useCase: int) -> dict[str, Any]:
    """Run a live use case now, without waiting for its schedule."""
    require(user, "admin")
    with request.app.state.run_lock, request.app.state.sessions.begin() as db:
        use_case = _need(db, useCase)
        if not use_case.live_enabled:
            raise HTTPException(409, "It is not live, or it is paused")
        if _busy(db):
            raise HTTPException(409, "A run is already in progress")
        jobs = _live_jobs(db, use_case, user.id)
    _submit_live(request.app, jobs)
    return {"runId": jobs[1]}


def run_due(request_app: Any, now: dt.datetime | None = None) -> bool:
    """Start the scheduled live run if one is due. Called by the service's clock."""
    now = now or dt.datetime.now().astimezone()
    jobs = None
    with request_app.state.run_lock, request_app.state.sessions.begin() as db:
        if _busy(db):
            return False
        live = select(UseCase).where(UseCase.live_enabled.is_(True))
        for use_case in db.scalars(live.order_by(UseCase.id)):
            spec = use_case.spec
            slot = studio.due_slot(studio.schedule_of(spec.get("graph")), now)
            if spec.get("paused") or slot is None:
                continue
            last = db.scalars(
                select(Run)
                .where(Run.mode == "live", Run.use_case_id == use_case.id)
                .order_by(Run.id.desc())
                .limit(1)
            ).first()
            since = studio.millis(last.created_at) if last else spec.get("liveAt", 0)
            if since < int(slot.timestamp() * 1000):
                jobs = _live_jobs(db, use_case, None)
                break
    if jobs is None:
        return False
    _submit_live(request_app, jobs)
    return True


# --- saving a use case ----------------------------------------------------------------


def _apply_settings(
    db: Session,
    config: Config,
    user: User,
    use_case: UseCase,
    graph: dict[str, Any] | None,
) -> list[str]:
    """The settings on the canvas become this use case's. Admins only."""
    if user.role != "admin" or not graph:
        return []
    wanted, problems = studio.graph_settings(config, graph)
    if problems:
        return problems
    if wanted != use_case.settings:
        use_case.settings = wanted
        audit.record(
            db, user.id, "settings.changed", "usecase", use_case.id, settings=wanted
        )
    return []


def _other_live(db: Session, use_case: UseCase) -> str:
    """Two use cases filing from the same ledger would be confusing: one at a time."""
    other = db.scalars(
        select(UseCase).where(UseCase.live_enabled.is_(True), UseCase.id != use_case.id)
    ).first()
    if other is None:
        return ""
    return (
        f"'{other.name}' is already live on this data: pause it or switch it off first"
    )


def _move(
    db: Session,
    config: Config,
    use_case: UseCase,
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
            use_case.live_enabled = False
            log(spec, "Switched off: back to a draft")
            audit.record(db, user.id, "live.off", "usecase", use_case.id)
            return [], None
        label = "Sandbox" if want == "sandbox" else "Go live"
        if want == "live" and user.role != "admin":
            problems.insert(0, "only an admin can go live")
        if want == "live" and not str(spec.get("owner", "")).strip():
            problems.insert(0, "the use case has no owner")
        if want == "live" and spec.get("kind") != "process-automation":
            problems.insert(
                0, "only a Process Automation use case runs on this pipeline"
            )
        if want == "live" and (other := _other_live(db, use_case)):
            problems.insert(0, other)
        if _busy(db):
            problems.insert(0, "a run is in progress, try again when it ends")
        if problems:
            log(spec, f"{label} refused: {problems[0]}")
            return [], None
        if want == "sandbox":
            attached = canvas_flow.upload_dataset_id(spec.get("graph"))
            datasets = (
                [_canvas_dataset(db, spec.get("graph"))]
                if attached is not None
                else [
                    d
                    for d in db.scalars(select(Dataset).order_by(Dataset.name))
                    if d.available
                ][:MAX_SANDBOX]
            )
            spec.update(stage="sandbox", sandboxAt=now, paused=False)
            log(
                spec, f"Promoted to the sandbox: dry runs on {len(datasets)} dataset(s)"
            )
            return [
                _new_run(db, use_case, d.id, "sandbox", user.id) for d in datasets
            ], None
        if want == "live":
            spec.update(stage="live", liveAt=now, paused=False)
            use_case.live_enabled = True
            log(spec, "Went live")
            audit.record(db, user.id, "live.on", "usecase", use_case.id)
            return [], _live_jobs(db, use_case, user.id)
        return [], None

    paused = bool(asked.get("paused", False))
    if stage == "live" and paused != bool(spec.get("paused", False)):
        if user.role != "admin":
            log(spec, "Pausing was refused: only an admin can")
            return [], None
        if not paused and (other := _other_live(db, use_case)):
            log(spec, f"Resume refused: {other}")
            return [], None
        spec["paused"] = paused
        use_case.live_enabled = not paused
        log(spec, "Paused" if paused else "Resumed")
        audit.record(
            db,
            user.id,
            "live.paused" if paused else "live.resumed",
            "usecase",
            use_case.id,
        )
    return [], None


def _stored(db: Session, asked: dict[str, Any]) -> UseCase | None:
    """The use case a save is for: by its id, else by when it was set up, so a second
    save that left before the first one answered does not make a copy."""
    ident = asked.get("id")
    if isinstance(ident, int):
        return db.get(UseCase, ident)
    created = asked.get("createdAt")
    if created is None:
        return None
    return next(
        (u for u in db.scalars(select(UseCase)) if u.spec.get("createdAt") == created),
        None,
    )


@router.put("/spec")
def save_spec(
    body: SaveSpec, request: Request, user: Me, config: Cfg
) -> dict[str, Any]:
    """Save one use case. One without an id is new and is added; nothing is replaced."""
    require(user, "admin", "analyst")
    if body.spec is not None and len(json.dumps(body.spec)) > MAX_SPEC_BYTES:
        raise HTTPException(413, "The use case is too large")
    asked = body.spec
    if asked is None:
        return {"spec": None, "version": 0, "problems": []}
    runs: list[int] = []
    live: tuple[int | None, int] | None = None
    with request.app.state.run_lock, request.app.state.sessions.begin() as db:
        app = readiness.app_config(db)
        use_case = _stored(db, asked)
        spec = {
            k: v
            for k, v in asked.items()
            if k not in studio_state.SERVER_KEYS and k != "id"
        }
        if use_case is None:
            if "id" in asked:
                raise HTTPException(404, "There is no such use case")
            use_case = UseCase(spec={}, version=0, settings={}, live_enabled=False)
            db.add(use_case)
            db.flush()
            audit.record(db, user.id, "usecase.created", "usecase", use_case.id)
        else:
            if body.version != use_case.version:
                raise HTTPException(
                    409, "Someone else changed the use case. Reloading it"
                )
            spec.update(
                {
                    k: use_case.spec[k]
                    for k in studio_state.SERVER_KEYS
                    if k in use_case.spec
                }
            )
        spec["insightsOffered"] = True
        spec["recommendationsOffered"] = True
        problems = _apply_settings(db, config, user, use_case, spec.get("graph"))
        use_case.name = str(spec.get("title") or "")[:160]
        use_case.owner = str(spec.get("owner", ""))[:160]
        runs, live = _move(db, config, use_case, user, spec, asked, problems)
        use_case.spec = dict(spec)
        use_case.version += 1
        app.setup_done = True
        app.name = use_case.name or app.name
        app.owner = use_case.owner
        studio_state.sync_live(db, app)
        reply = {**_spec(use_case, config), "problems": problems}
        ident = use_case.id
    for run_id in runs:
        request.app.state.runner.submit(run_id)
    if live is not None:
        _submit_live(request.app, live)
    if runs or live is not None:
        # In background mode the runs are only queued; otherwise they have finished.
        with request.app.state.sessions() as db:
            reply.update(_spec(db.get(UseCase, ident), config))
    return reply
