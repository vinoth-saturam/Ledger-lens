"""The routes for business and subject areas, the semantic layer, KPI suggestions, the warehouse,
the knowledge graph and the "what happens here" account of each step."""

from __future__ import annotations

import hashlib
import json
import logging
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from contract.model import Message, ModelError
from service import (
    audit,
    catalog,
    insights,
    lineage,
    quality,
    readiness,
    studio,
    studio_api,
    studio_state,
)
from service.api import Body, Cfg, Db, Me, require
from service.graphstore import GraphStore
from service.models import (
    AuditEntry,
    Dataset,
    KpiProposalRow,
    StepExplanation,
    UseCase,
)
from service.warehouse import Warehouse, slug
from usecase.run import ROOT, load_block

router = APIRouter(prefix="/api/insights")
logger = logging.getLogger("shelfguard.insights")


class NewBusinessArea(Body):
    name: str = Field(max_length=120)
    description: str = Field(default="", max_length=1000)
    user: str = Field(default="", max_length=120)


class NewSubjectArea(Body):
    name: str = Field(max_length=120)
    description: str = Field(default="", max_length=1000)
    problem: str = Field(max_length=2000)
    tables: list[str] = Field(default_factory=list, max_length=60)
    # The subject area whose canvas this one was copied from, as "area:subject" or just the subject key
    copy_from: str = Field(default="", max_length=121)


class Decision(Body):
    action: str = Field(max_length=10)
    note: str = Field(default="", max_length=1000)


def _dataset(db: Session, use_case_id: int | None = None) -> Dataset | None:
    return studio.dataset_for_use_case(db, use_case_id)


def _need_dataset(db: Session, use_case_id: int | None = None) -> Dataset:
    found = _dataset(db, use_case_id)
    if found is None:
        raise HTTPException(400, "There is no dataset. Run `make data`, then restart")
    return found


def _kpi(db: Session, dataset: Dataset, kpi_id: str) -> KpiProposalRow:
    row = db.scalar(
        select(KpiProposalRow).where(
            KpiProposalRow.dataset_id == dataset.id, KpiProposalRow.kpi_id == kpi_id
        )
    )
    if row is None:
        raise HTTPException(404, "There is no such KPI")
    return row


def _warehouse(request: Request) -> Warehouse:
    w: Warehouse = request.app.state.warehouse
    return w


def _graphs(request: Request) -> GraphStore:
    g: GraphStore = request.app.state.graphs
    return g


# --- where things stand ---------------------------------------------------------------


@router.get("/status")
def status(
    request: Request, db: Db, user: Me, useCase: int | None = None
) -> dict[str, Any]:
    dataset = _dataset(db, useCase)
    warehouse = _warehouse(request).status()
    last = None
    if dataset and warehouse["connected"]:
        try:
            last = _warehouse(request).last_sync(dataset.name)
        except Exception:
            last = None
    semantic = insights.latest_semantic(db, dataset.id) if dataset else None
    kpis = (
        list(
            db.scalars(
                select(KpiProposalRow).where(KpiProposalRow.dataset_id == dataset.id)
            )
        )
        if dataset
        else []
    )
    return {
        "dataset": dataset.name if dataset else None,
        "schemaPrefix": slug(dataset.name) if dataset else None,
        "warehouse": {**warehouse, "lastSync": last},
        "neo4j": _graphs(request).status(),
        "semantic": None
        if semantic is None
        else {
            "source": semantic.source,
            "entities": len(semantic.model.get("entities", [])),
            "measures": len(semantic.model.get("measures", [])),
            "runId": semantic.run_id,
        },
        "kpis": {
            s: sum(1 for k in kpis if k.status == s)
            for s in ("proposed", "approved", "rejected")
        },
    }


# --- business and subject areas -------------------------------------------------------


@router.get("/areas")
def areas(db: Db, user: Me, useCase: int | None = None) -> dict[str, Any]:
    dataset = _dataset(db, useCase)
    return {"areas": insights.area_tree(db, dataset.id if dataset else None)}


@router.get("/tables")
def tables(db: Db, user: Me, useCase: int | None = None) -> dict[str, Any]:
    """The tables a subject area may use, with what the semantic layer says about them."""
    dataset = _dataset(db, useCase)
    described: dict[str, dict[str, Any]] = {}
    if dataset:
        row = insights.latest_semantic(db, dataset.id)
        for e in row.model.get("entities", []) if row else []:
            described[e["table"]] = {
                "description": e.get("description", ""),
                "rows": e.get("row_count", 0),
                "columns": [c["name"] for c in e.get("columns", [])],
            }
    names = sorted(insights.known_tables(db, dataset.id if dataset else None))
    return {"tables": [{"name": n, **described.get(n, {})} for n in names]}


@router.post("/areas", status_code=201)
def new_business_area(body: NewBusinessArea, db: Db, user: Me) -> dict[str, Any]:
    require(user, "admin", "analyst")
    try:
        row = insights.create_business_area(
            db, user, body.name, body.description, body.user
        )
    except insights.InsightError as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"key": row.key, "name": row.name}


@router.post("/areas/{key}/subjects", status_code=201)
def new_subject_area(
    key: str,
    body: NewSubjectArea,
    request: Request,
    db: Db,
    user: Me,
    useCase: int | None = None,
) -> dict[str, Any]:
    require(user, "admin", "analyst")
    dataset = _dataset(db, useCase)
    try:
        row = insights.create_subject_area(
            db, user, key, body.name, body.description, body.problem, body.tables,
            dataset.id if dataset else None, body.copy_from.split(":")[-1],
        )  # fmt: skip
    except insights.InsightError as exc:
        raise HTTPException(409, str(exc)) from exc
    graphs = _graphs(request)
    if graphs.configured:
        try:
            graphs.sync_areas(insights.graph_areas(db))
        except Exception:
            logger.exception("Neo4j did not take the new area")
    return {
        "key": row.key,
        "name": row.name,
        "next": "Run 'Suggest KPIs' so the semantic layer checks what this area needs and proposes KPIs",
    }


@router.patch("/areas/{key}/subjects/{subject_key}")
def edit_subject_area(
    key: str,
    subject_key: str,
    body: NewSubjectArea,
    request: Request,
    db: Db,
    user: Me,
    useCase: int | None = None,
) -> dict[str, Any]:
    require(user, "admin", "analyst")
    dataset = _dataset(db, useCase)
    try:
        row = insights.update_subject_area(
            db,
            user,
            key,
            subject_key,
            body.name,
            body.description,
            body.problem,
            body.tables,
            dataset.id if dataset else None,
        )
    except insights.InsightError as exc:
        raise HTTPException(409, str(exc)) from exc
    graphs = _graphs(request)
    if graphs.configured:
        try:
            graphs.sync_areas(insights.graph_areas(db))
        except Exception:
            logger.exception("Neo4j did not take the edited area")
    return {
        "key": row.key,
        "name": row.name,
        "description": row.description,
        "problem": row.problem,
        "tables": row.tables,
    }


@router.delete("/areas/{key}/subjects/{subject_key}")
def remove_subject_area(
    key: str, subject_key: str, request: Request, db: Db, user: Me
) -> dict[str, Any]:
    require(user, "admin", "analyst")
    with request.app.state.run_lock:
        if studio_api._busy(db):
            raise HTTPException(
                409, "Wait for the current run to finish before deleting a Subject Area"
            )
        try:
            changed = insights.delete_subject_area(db, user, key, subject_key)
            studio_state.sync_live(db, readiness.app_config(db))
        except insights.InsightError as exc:
            raise HTTPException(409, str(exc)) from exc
    graphs = _graphs(request)
    if graphs.configured:
        try:
            graphs.delete_subject_area(f"{key}/{subject_key}")
            graphs.sync_areas(insights.graph_areas(db))
            for dataset in db.scalars(select(Dataset)):
                graphs.sync_kpis(slug(dataset.name), insights.graph_kpis(db, dataset))
        except Exception:
            logger.exception("Neo4j did not remove the deleted area")
    return {"deleted": True, "useCasesUpdated": changed}


# --- the semantic layer and the KPI suggestions ---------------------------------------


@router.get("/semantic")
def semantic(db: Db, user: Me, useCase: int | None = None) -> dict[str, Any]:
    dataset = _need_dataset(db, useCase)
    row = insights.latest_semantic(db, dataset.id)
    if row is None:
        return {"model": None}
    return {"model": row.model, "source": row.source, "runId": row.run_id}


@router.get("/kpis")
def kpis(
    db: Db, user: Me, status: str = "", area: str = "", useCase: int | None = None
) -> dict[str, Any]:
    dataset = _dataset(db, useCase)
    if dataset is None:
        return {"kpis": []}
    query = select(KpiProposalRow).where(KpiProposalRow.dataset_id == dataset.id)
    if status:
        query = query.where(KpiProposalRow.status == status)
    if area:
        query = query.where(KpiProposalRow.area_key == area)
    rows = db.scalars(query.order_by(KpiProposalRow.id))
    return {"kpis": [insights.kpi_view(r) for r in rows]}


@router.get("/kpis/{kpi_id}")
def kpi_detail(
    kpi_id: str, request: Request, db: Db, user: Me, useCase: int | None = None
) -> dict[str, Any]:
    dataset = _need_dataset(db, useCase)
    row = _kpi(db, dataset, kpi_id)
    view = insights.kpi_view(row)
    sem = insights.latest_semantic(db, dataset.id)
    entities = {e["table"]: e for e in (sem.model.get("entities", []) if sem else [])}
    lineage: list[dict[str, Any]] = [
        {
            "table": t,
            "layer": t.split(".")[0],
            "meaning": entities.get(t, {}).get("description", ""),
            "rows": entities.get(t, {}).get("row_count", 0),
        }
        for t in row.sources
    ]
    graph: dict[str, Any] = {}
    graphs = _graphs(request)
    if graphs.configured:
        try:
            graph = graphs.lineage(slug(dataset.name), row.kpi_id)
        except Exception:
            graph = {}
    history = [
        {
            "at": a.at.isoformat(),
            "action": a.action,
            "by": a.user_id,
            "detail": a.detail,
        }
        for a in db.scalars(
            select(AuditEntry)
            .where(AuditEntry.entity == "kpi", AuditEntry.entity_id == str(row.id))
            .order_by(AuditEntry.id)
        )
    ]
    if row.status == "approved":
        when = "computed" if row.computed_run_id else "will be computed in the next run"
    elif row.status == "proposed":
        when = "not computed until it is approved; the run after the approval is the first to compute it"
    else:
        when = "turned down: never computed"
    return {
        **view,
        "lineage": lineage,
        "steps": ["load", "kpis", "semantic", "proposals", "approved"],
        "graphLineage": graph,
        "history": history,
        "when": when,
    }


@router.post("/kpis/{kpi_id}/decision")
def kpi_decision(
    kpi_id: str,
    body: Decision,
    request: Request,
    db: Db,
    user: Me,
    useCase: int | None = None,
) -> dict[str, Any]:
    dataset = _need_dataset(db, useCase)
    row = _kpi(db, dataset, kpi_id)
    try:
        insights.decide(db, user, row, body.action, body.note)
    except insights.InsightError as exc:
        if "Only an admin" in str(exc):
            raise HTTPException(403, str(exc)) from exc
        raise HTTPException(409, str(exc)) from exc
    db.flush()
    graphs = _graphs(request)
    if graphs.configured:
        try:
            graphs.sync_kpis(slug(dataset.name), insights.graph_kpis(db, dataset))
        except Exception:
            logger.exception("Neo4j did not take the KPI decision")
    return insights.kpi_view(row)


@router.post("/suggest", status_code=202)
def suggest(
    request: Request, user: Me, config: Cfg, useCase: int | None = None
) -> dict[str, Any]:
    """Run the pipeline up to the KPI proposals (a dry run) and ask the agent again."""
    require(user, "admin", "analyst")
    with request.app.state.run_lock, request.app.state.sessions.begin() as db:
        use_case: UseCase = studio_api._need(db, useCase)
        graph = studio.canvas_of(config, use_case.spec)
        problems = studio.graph_problems(config, graph, full=False) if graph else []
        if problems:
            raise HTTPException(409, f"The flow can't run: {problems[0]}")
        if studio_api._busy(db):
            raise HTTPException(409, "A run is already in progress")
        run_id = studio_api._new_run(
            db,
            use_case,
            studio_api._canvas_dataset(db, graph).id,
            "step",
            user.id,
            "proposals",
        )
        audit.record(db, user.id, "kpi.suggest", "run", run_id)
    request.app.state.runner.submit(run_id, force_agent=True)
    return {"runId": run_id}


@router.get("/recommendations")
def recommendations(
    db: Db, user: Me, config: Cfg, useCase: int | None = None
) -> dict[str, Any]:
    """The AI recommendations of the run the report shows, one set per Subject Area. None when the
    canvas has no card for them, or its last run was without it."""
    found = studio_api._find(db, useCase)
    rows = studio.shown_advice(db, config, found.id if found else None)
    return {"areas": [insights.advice_view(r) for r in rows]}


@router.post("/recommendations", status_code=202)
def recommend(
    request: Request, user: Me, config: Cfg, useCase: int | None = None
) -> dict[str, Any]:
    """Run the flow up to the recommendations (a dry run) and ask the agent again."""
    require(user, "admin", "analyst")
    step = studio.RECOMMEND
    with request.app.state.run_lock, request.app.state.sessions.begin() as db:
        use_case: UseCase = studio_api._need(db, useCase)
        graph = studio.canvas_of(config, use_case.spec)
        problems = studio.graph_problems(config, graph, full=False) if graph else []
        if problems:
            raise HTTPException(409, f"The flow can't run: {problems[0]}")
        if not studio.runs_step(config, graph, step):
            raise HTTPException(
                409,
                "The AI recommendations card is not on this canvas, or not connected",
            )
        if studio_api._busy(db):
            raise HTTPException(409, "A run is already in progress")
        dataset = studio_api._canvas_dataset(db, graph)
        run_id = studio_api._new_run(db, use_case, dataset.id, "step", user.id, step)
        audit.record(db, user.id, "recommendation.ask", "run", run_id)
    request.app.state.runner.submit(run_id, force_agent=True)
    return {"runId": run_id}


# --- the warehouse and the knowledge graph --------------------------------------------


@router.get("/warehouse/tables")
def warehouse_tables(
    request: Request, db: Db, user: Me, useCase: int | None = None
) -> dict[str, Any]:
    dataset = studio.dataset_for_use_case(db, useCase)
    if dataset is None:
        raise HTTPException(400, "There is no dataset for this canvas")
    warehouse = _warehouse(request)
    if not warehouse.configured:
        return {"connected": False, "tables": []}
    try:
        return {
            "connected": True,
            "schemaPrefix": slug(dataset.name),
            "tables": warehouse.catalog(dataset.name),
        }
    except Exception as exc:
        raise HTTPException(
            503, f"The warehouse could not be read: {type(exc).__name__}"
        ) from exc


@router.get("/warehouse/quality")
def warehouse_quality(
    request: Request, db: Db, user: Me, useCase: int | None = None
) -> dict[str, Any]:
    """The checks on the tables the last run built, before a report reads them. Reads only."""
    dataset = studio.dataset_for_use_case(db, useCase)
    warehouse = _warehouse(request)
    if dataset is None or not warehouse.configured:
        return {"connected": False, "checks": [], "passed": 0}
    try:
        tables = warehouse.catalog(dataset.name)
        limit = None if dataset.filing_limit is None else float(dataset.filing_limit)
        found = quality.finished(
            lambda sql: warehouse.query(dataset.name, sql), tables, limit
        )
    except Exception as exc:
        raise HTTPException(
            503, f"The warehouse could not be checked: {type(exc).__name__}"
        ) from exc
    return {"connected": True, **found}


@router.get("/report-sources")
def report_sources(
    db: Db, user: Me, config: Cfg, useCase: int | None = None
) -> dict[str, Any]:
    """Every report, whether it has been run on this dataset, and the tables behind it."""
    return lineage.report_sources(db, config, studio.dataset_for_use_case(db, useCase))


@router.get("/warehouse/preview")
def warehouse_preview(
    request: Request,
    db: Db,
    user: Me,
    table: str,
    limit: int = 20,
    offset: int = 0,
    useCase: int | None = None,
) -> dict[str, Any]:
    dataset = studio.dataset_for_use_case(db, useCase)
    if dataset is None:
        raise HTTPException(400, "There is no dataset for this canvas")
    layer, _, name = table.partition(".")
    if (
        layer not in ("raw", "clean", "kpi", "semantic")
        or not name.replace("_", "").isalnum()
    ):
        raise HTTPException(
            400, "Name a table as layer.name, for example clean.deductions"
        )
    start = max(int(offset), 0)
    try:
        warehouse = _warehouse(request)
        rows = warehouse.query(
            dataset.name,
            f"select * from {layer}.{name} offset {start}",
            min(max(limit, 1), 100),
        )
        total = warehouse.query(
            dataset.name, f"select count(*) as n from {layer}.{name}", 1
        )[0]["n"]
    except Exception as exc:
        raise HTTPException(
            503, f"The warehouse could not be read: {type(exc).__name__}"
        ) from exc
    return {
        "table": table,
        "offset": start,
        "total": int(total),
        "rows": json.loads(json.dumps(rows, default=str)),
    }


@router.get("/graph")
def graph(
    request: Request, db: Db, user: Me, useCase: int | None = None
) -> dict[str, Any]:
    dataset = _need_dataset(db, useCase)
    graphs = _graphs(request)
    if not graphs.configured:
        return {"connected": False}
    try:
        return {"connected": True, **graphs.overview(slug(dataset.name))}
    except Exception as exc:
        raise HTTPException(
            503, f"Neo4j could not be read: {type(exc).__name__}"
        ) from exc


@router.get("/graph/lineage")
def graph_lineage(
    request: Request, db: Db, user: Me, useCase: int | None = None
) -> dict[str, Any]:
    """The lineage of this canvas's Business Area and Subject Area(s), for the graph view."""
    dataset = _need_dataset(db, useCase)
    graphs = _graphs(request)
    if not graphs.configured:
        return {"connected": False, "nodes": [], "edges": []}
    use_case = studio_api._need(db, useCase)
    scope = insights.canvas_scope(use_case.spec)
    keys = [a["key"] for a in insights.area_scopes(db, scope)]
    try:
        return {
            "connected": True,
            **graphs.scope_graph(slug(dataset.name), keys),
        }
    except Exception as exc:
        raise HTTPException(
            503, f"Neo4j could not be read: {type(exc).__name__}"
        ) from exc


@router.get("/graph/node/{uid}")
def graph_node(
    uid: str, request: Request, db: Db, user: Me, useCase: int | None = None
) -> dict[str, Any]:
    dataset = _need_dataset(db, useCase)
    graphs = _graphs(request)
    if not graphs.configured:
        raise HTTPException(503, "Neo4j is not connected")
    try:
        return graphs.neighbors(slug(dataset.name), uid)
    except Exception as exc:
        raise HTTPException(
            503, f"Neo4j could not be read: {type(exc).__name__}"
        ) from exc


# --- what happens in each step --------------------------------------------------------

EXPLAIN_SYSTEM = (
    "You explain one step of a business process to a finance analyst who will not read code. "
    "Write 2 to 4 plain sentences: what this step does in this use case, what it takes in and "
    "from where, and what it hands on and who uses it. Use the names given. Do not invent "
    "anything that is not in the facts. No headings, no lists."
)


def _narrate(
    request: Request, db: Session, block: str, facts: dict[str, Any]
) -> tuple[str, str]:
    manifest = load_block(ROOT / "blocks", block).manifest
    # The text is kept per block and per what it was written from: a block whose ports or
    # settings changed gets a new explanation, not the old one
    stamp = f"{manifest.version}-{hashlib.sha1(json.dumps(facts, sort_keys=True, default=str).encode()).hexdigest()[:10]}"
    cached = db.scalar(
        select(StepExplanation).where(
            StepExplanation.block == block, StepExplanation.version == stamp
        )
    )
    if cached is not None:
        return cached.text, "model"
    try:
        model = request.app.state.make_model()
        if model is None:
            return manifest.description, "manifest"
        reply = model.complete(
            [
                Message(role="system", content=EXPLAIN_SYSTEM),
                Message(role="user", content=json.dumps(facts, default=str)),
            ],
            purpose=f"explain {block}",
            max_tokens=400,
        )
    except ModelError:
        return manifest.description, "manifest"
    text = reply.parsed.strip()
    if not text:
        return manifest.description, "manifest"
    db.add(StepExplanation(block=block, version=stamp, text=text, model=model.label))
    return text, "model"


WHY_SYSTEM = (
    "You tell a finance analyst why each step of a process is used for one Business Area and Subject Area. "
    "Reply with a JSON object only: its keys are the step ids you are given, each value one or two plain "
    "sentences saying why THIS Subject Area needs that step, in terms of its problem and tables. Use only the "
    "facts given; do not invent. No markdown."
)


def _why_fallback(info: dict[str, Any]) -> str:
    use = info.get("use_when") or []
    return str(use[0] if use else info.get("description", "")).rstrip(".") + "."


@router.get("/why")
def why(
    request: Request, db: Db, user: Me, config: Cfg, useCase: int | None = None
) -> dict[str, Any]:
    """Why each block on this canvas is used for its Business Area / Subject Area: one answer for
    the whole canvas, written by the model once per set of blocks and scope, then kept."""
    use_case = studio_api._need(db, useCase)
    scope = insights.canvas_scope(use_case.spec)
    served = insights.area_scopes(db, scope)
    graph = use_case.spec.get("graph") or {}
    on = {
        str(n["type"])[3:]
        for n in graph.get("nodes", [])
        if str(n.get("type", "")).startswith("sg-") and not n.get("off")
    }
    infos: dict[str, dict[str, Any]] = {}
    for step in catalog.all_steps(config):
        if step.block and step.id in on:
            manifest = load_block(ROOT / "blocks", step.block).manifest
            infos[step.id] = {
                "title": catalog.STEP_INFO.get(step.id, ("", step.id))[1],
                "description": manifest.description,
                "use_when": manifest.use_when,
                "takes": [p.name for p in manifest.inputs],
                "hands_on": [p.name for p in manifest.outputs],
            }
    scope_facts = [
        {k: a[k] for k in ("business_area", "subject_area", "problem", "tables")}
        for a in served
    ]
    facts = {"scope": scope_facts, "steps": infos}
    stamp = hashlib.sha1(
        json.dumps(facts, sort_keys=True, default=str).encode()
    ).hexdigest()[:12]
    label = f"why:{stamp}"
    cached = db.scalar(
        select(StepExplanation).where(
            StepExplanation.block == label, StepExplanation.version == "1"
        )
    )
    answers: dict[str, str] = {}
    source = "rules"
    if cached is not None:
        try:
            answers = {str(k): str(v) for k, v in json.loads(cached.text).items()}
            source = "model"
        except ValueError:
            answers = {}
    if not answers and infos:
        try:
            model = request.app.state.make_model()
            if model is not None:
                reply = model.complete(
                    [
                        Message(role="system", content=WHY_SYSTEM),
                        Message(role="user", content=json.dumps(facts, default=str)),
                    ],
                    purpose="why each block",
                    max_tokens=2500,
                )
                text = reply.parsed.strip()
                text = text[text.find("{") : text.rfind("}") + 1]
                got = json.loads(text)
                answers = {
                    k: str(got[k]).strip() for k in infos if str(got.get(k, "")).strip()
                }
                if answers:
                    source = "model"
                    db.add(
                        StepExplanation(
                            block=label,
                            version="1",
                            text=json.dumps(answers),
                            model=model.label,
                        )
                    )
        except (ModelError, ValueError, KeyError):
            answers = {}
    return {
        "source": source,
        "scope": [f"{a['business_area']} / {a['subject_area']}" for a in served],
        "steps": [
            {"step": k, "title": v["title"], "why": answers.get(k) or _why_fallback(v)}
            for k, v in infos.items()
        ],
    }


@router.get("/explain/{step_id}")
def explain(
    step_id: str,
    request: Request,
    db: Db,
    user: Me,
    config: Cfg,
    useCase: int | None = None,
) -> dict[str, Any]:
    steps = {s.id: s for s in catalog.all_steps(config) if s.block}
    step = steps.get(step_id)
    if step is None or step.block is None:
        raise HTTPException(404, "That step is not part of the pipeline")
    manifest = load_block(ROOT / "blocks", step.block).manifest
    title = catalog.STEP_INFO.get(step_id, ("", step_id))[1]
    sources = {
        k: str(v).lstrip("$").split(".")[0]
        for k, v in step.inputs.items()
        if isinstance(v, str) and v.startswith("$")
    }
    inputs = [
        {
            "name": p.name,
            "type": p.type,
            "description": p.description,
            "from": sources.get(p.name),
            "fromTitle": catalog.STEP_INFO.get(sources.get(p.name, ""), ("", ""))[1]
            or None,
        }
        for p in manifest.inputs
    ]
    last = studio.step_detail(db, useCase, step_id) if useCase else None
    facts = {
        "step": title,
        "block": manifest.name,
        "description": manifest.description,
        "takes_in": inputs,
        "hands_on": [p.model_dump() for p in manifest.outputs],
        "reads_tables": manifest.data_needed,
        "writes": manifest.writes,
        "use_case": "ShelfGuard: dispute promotion deductions that were not earned (CPG)",
    }
    narration, source = _narrate(request, db, step.block, facts)
    return {
        "step": step_id,
        "title": title,
        "block": manifest.name,
        "version": manifest.version,
        "what": manifest.description,
        "narration": narration,
        "narrationSource": source,
        "useWhen": manifest.use_when,
        "notFor": manifest.not_for,
        "inputs": inputs,
        "outputs": [p.model_dump() for p in manifest.outputs],
        "reads": manifest.data_needed,
        "writes": manifest.writes,
        "usesModel": (ROOT / "blocks" / step.block / "prompt.md").exists(),
        "lastRun": last,
    }
