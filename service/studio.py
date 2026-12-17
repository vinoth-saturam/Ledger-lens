"""The backend's side of the Studio: real data in the shapes the screens already use.

catalog   what the Studio offers: the business area, the blocks (one per pipeline step),
          and the flow on the canvas, read from usecase.yaml and the manifests
runs      test, sandbox and live runs as the Runs screen lists them
report    figures, breakdowns and the cases waiting for a person, from the latest run
pages     what the rail's pages list: use cases, one step's last run, monitoring, set-up
"""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import json
import os
from collections.abc import Callable
from decimal import Decimal
from typing import Any

import yaml
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from service import canvas_flow, catalog, insights, notify, quality
from service.config import LOCKED_SETTINGS, ROOT, Config
from service.models import (
    AuditEntry,
    BusinessArea,
    Case,
    Dataset,
    Dispute,
    KpiProposalRow,
    Notification,
    RecommendationRow,
    Run,
    RunFinding,
    RunStep,
    SubjectArea,
    UseCase,
    User,
)
from service.readiness import app_config
from usecase.run import load_block

PREFIX = "sg-"
# The steps a Subject Area that a person added starts from: load the data and build the KPI layer. The
# steps that must run before them come with them; every other block is in the library to drag on.
MADE_STARTER = ("load", "kpis")
# When a connection fires, as in Azure Data Factory's activity dependencies: out = on success
# (the default), fail = on failure, done = on completion (either way). Same list as
# frontend/src/lib/conditions.ts.
EDGE_CONDITIONS = ("out", "fail", "done", "yes", "no")
# The kinds of use case this installation can run. The others (analytics, decision,
# optimization) have no blocks behind them yet, so the Studio does not offer them.
SUPPORTED_KINDS = ("process-automation",)
CORE = "core-"  # blocks that work in any use case; see blocks/layers.yaml
QUEUE = "sg-queue"
SCHEDULES = (
    "On demand",
    "Every Monday, 07:00",
    "Every weekday, 07:00",
    "First of the month, 07:00",
)
COLUMN_W = 376  # COL_W in the front end
ROW_H = 220
# The canvas columns of a Process Automation use case: Sense, Check, Approve, Act.
COLUMNS = (
    ("load", "parse", "extract", "agreements", "graph", "notes", "kpis"),
    ("match", "refs", "rules", "agent", "final", "verify", "selfcheck"),
    ("route",),
    ("cap", "file", "rollback", "outcomes", "forecast", "roi"),
    ("anomaly", "visitplan", "score", "opportunities", "reorder", "passthrough"),
    catalog.INSIGHT_IDS,
)
RECOMMEND = "recommend"  # the AI recommendations step (usecase/insights.yaml)
AREA_ID = "commercial-finance"
SUBJECT_ID = "promotion-deductions"
# The statement's own use case as one Subject Area, first in the library: its canvas is the six
# stages the statement lists (and nothing else), its reports are the run's results and the checks
# that the pass test rests on. Every other Subject Area is a business view of the same pipeline.
STATEMENT_ID = "shelfguard-report"
STATEMENT_STEPS = (
    "load", "parse", "extract", "agreements", "graph", "notes", "kpis",
    "match", "refs", "rules", "agent", "final", "verify", "selfcheck",
    "route", "cap", "file", "rollback", "outcomes",
)  # fmt: skip
# The reports each built-in subject area shows. A subject area someone copies from one of them shows
# the same reports, named after itself.
SUBJECT_REPORTS: dict[str, tuple[str, ...]] = {
    STATEMENT_ID: ("results", "validation"),
    "promotion-deductions": ("retailers", "queue"),
    "dispute-recovery": ("ledger", "queue"),
    "recovery-forecast": ("forecast", "queue"),
    "promotion-roi": ("roi",),
    "promotion-pass-through": ("passthrough",),
    "revenue-opportunities": ("opportunities",),
    "promotion-agreements": ("agreements",),
    "store-execution": ("compliance",),
    "sales-performance": ("sales",),
    "promotion-reorder": ("reorder",),
}
KAM_AREA_ID = "key-account-management"
ACCOUNT_MANAGER = "Key account manager"
TITLE = "ShelfGuard: dispute unearned promotion deductions"
GOAL = (
    "Check every retailer promotion deduction against its signed agreement and the "
    "proof that the promotion ran, and dispute the ones that were not earned."
)
KPIS = ("Deducted", "Disputable", "Auto-filed", "Held")
ONTOLOGY = ROOT / "graph" / "ontology.yaml"
STATEMENT_PROBLEM = (
    "Dispute promotion deductions that were not earned: match each deduction to its agreement, check the "
    "proof the promotion ran, file within the limit and send the rest to the analyst."
)
STATEMENT_ABOUT = (
    "The statement's use case as it runs: load, read agreements, match, check the proof, file or hold, "
    "track outcomes. Its reports are what the run decided and the checks behind the pass test."
)
# What each report is called on screen; service/reports.py builds them.
REPORT_TITLES = {
    "retailers": "Retailer scorecard",
    "queue": "Analyst queue",
    "ledger": "Dispute ledger",
    "compliance": "Store compliance",
    "agreements": "Agreement register",
    "sales": "Promotion sales lift",
    "forecast": "Recovery forecast",
    "roi": "Promotion ROI",
    "reorder": "Promotion reorder",
    "passthrough": "Promotion pass-through",
    "opportunities": "Revenue opportunities",
    "results": "Run results",
    "validation": "Validation",
}
# Steps a canvas may leave out: nothing downstream reads them, so a run needs no card for them
OPTIONAL_STEPS = (
    "forecast",
    "roi",
    "anomaly",
    "visitplan",
    "score",
    "opportunities",
    "reorder",
    "passthrough",
)
# A step that reads other optional steps is drawn after them, one connection from each
FED_BY = {"opportunities": ("roi", "anomaly", "visitplan", "score")}
APPROVER = "Deductions analyst"


# --- the catalog and the flow ---------------------------------------------------------


def _field(key: str, description: str, default: Any) -> dict[str, Any] | None:
    """A block setting as the properties panel edits it. Empty means the default."""
    if isinstance(default, dict) or (
        isinstance(default, list) and any(not isinstance(v, str) for v in default)
    ):
        return None
    label = key.replace("_", " ").capitalize()
    shown = ", ".join(default) if isinstance(default, list) else default
    shown = (
        "not set"
        if shown in (None, "")
        else str(shown).lower()
        if isinstance(shown, bool)
        else str(shown)
    )
    if len(shown) > 80:
        shown = shown[:77] + "..."
    field: dict[str, Any] = {
        "key": key,
        "label": label,
        "hint": f"{description} Default: {shown}.",
    }
    if isinstance(default, bool):
        return {
            **field,
            "type": "select",
            "options": ["true", "false"],
            "placeholder": "Default",
        }
    if isinstance(default, int | float):
        return {**field, "type": "number", "min": 0}
    if isinstance(default, list):
        return {**field, "type": "tags", "placeholder": "Default list"}
    return {**field, "type": "text", "placeholder": "Default"}


def _sentence(text: str) -> str:
    head = " ".join(text.split()).split(". ")[0]
    return head if head.endswith(".") else head + "."


def pipeline_steps(config: Config) -> list[str]:
    return [s.id for s in catalog.usecase(config).steps if s.block]


def all_step_ids(config: Config) -> list[str]:
    """The pipeline's steps, then the insight steps (semantic layer, KPI proposals, approved KPIs)."""
    return [s.id for s in catalog.all_steps(config) if s.block]


def with_second_opinion(graph: dict[str, Any] | None) -> dict[str, Any] | None:
    """A saved canvas drawn before the self-check step existed gets its card between "Check every
    citation" and "Route by the filing limit". Without it the route step has nothing to read."""
    if not graph:
        return graph
    nodes = list(graph.get("nodes", []))
    if any(n.get("type") == PREFIX + "selfcheck" for n in nodes):
        return graph
    verify = next((n for n in nodes if n.get("type") == PREFIX + "verify"), None)
    route = next((n for n in nodes if n.get("type") == PREFIX + "route"), None)
    edges = list(graph.get("edges", []))
    link = next(
        (
            e
            for e in edges
            if verify
            and route
            and e.get("from") == verify["id"]
            and e.get("to") == route["id"]
        ),
        None,
    )
    if verify is None or route is None or link is None:
        return graph
    ids = {n.get("id") for n in nodes}
    node_id = "selfcheck" if "selfcheck" not in ids else "selfcheck-step"
    column = [n.get("y", 0) for n in nodes if n.get("x") == verify.get("x")]
    nodes.append(
        {
            "id": node_id,
            "type": PREFIX + "selfcheck",
            "title": catalog.STEP_INFO["selfcheck"][1],
            "description": "Works each fileable finding out again on its own and holds any that differ.",
            "x": verify.get("x", 0),
            "y": max(column, default=0) + ROW_H,
            "config": {},
        }
    )
    edges = [e for e in edges if e is not link]
    edges.append(
        {
            "id": f"e-{verify['id']}-{node_id}",
            "from": verify["id"],
            "to": node_id,
            "port": link.get("port", "out"),
        }
    )
    edges.append(
        {
            "id": f"e-{node_id}-{route['id']}",
            "from": node_id,
            "to": route["id"],
            "port": "out",
        }
    )
    return {**graph, "nodes": nodes, "edges": edges}


def with_prerequisites(
    config: Config, graph: dict[str, Any] | None
) -> dict[str, Any] | None:
    """A saved canvas that has a step but not a step it reads from (a canvas made from a starter flow
    drawn before the dependency was known) gets the missing cards, just before the first step that
    needs them. A card the person switched off is left as it is: that is their choice."""
    if not graph:
        return graph
    nodes = list(graph.get("nodes", []))
    present = {
        str(n["type"]).removeprefix(PREFIX): n
        for n in nodes
        if str(n.get("type", "")).startswith(PREFIX)
    }
    spec = catalog.usecase(config)
    needs = upstream(spec)
    order = [s.id for s in spec.steps if s.block]
    missing = {
        m
        for step_id in present
        if not present[step_id].get("off")
        for m in needs.get(step_id, [])
        if m not in present and m not in FED_BY.get(step_id, ())
    }
    if not missing:
        return graph
    wanted = [s for s in order if s in missing]
    consumer = next(
        (s for s in order if s in present and set(needs.get(s, [])) & set(wanted)),
        None,
    )
    if consumer is None:
        return graph
    target = present[consumer]["id"]
    edges = list(graph.get("edges", []))
    incoming = [e for e in edges if e.get("to") == target]
    ids = {n.get("id") for n in nodes}
    blocks = {s.id: s.block for s in spec.steps if s.block}
    x = present[consumer].get("x", 0)
    y = max((n.get("y", 0) for n in nodes if n.get("x") == x), default=0)
    chain: list[str] = []
    for step_id in wanted:
        y += ROW_H
        node_id = step_id if step_id not in ids else f"{step_id}-needed"
        ids.add(node_id)
        manifest = load_block(ROOT / "blocks", str(blocks[step_id])).manifest
        nodes.append(
            {
                "id": node_id,
                "type": PREFIX + step_id,
                "title": catalog.STEP_INFO.get(step_id, ("", step_id))[1],
                "description": _sentence(manifest.description),
                "x": x,
                "y": y,
                "config": {},
            }
        )
        chain.append(node_id)
    if incoming:
        # The cards go in line between whatever led to the step and the step itself
        edges = [e for e in edges if e not in incoming]
        first = chain[0]
        for e in incoming:
            edges.append({**e, "to": first})
        previous = first
        for node_id in chain[1:]:
            edges.append(
                {
                    "id": f"e-{previous}-{node_id}",
                    "from": previous,
                    "to": node_id,
                    "port": "out",
                }
            )
            previous = node_id
        edges.append(
            {
                "id": f"e-{previous}-{target}",
                "from": previous,
                "to": target,
                "port": "out",
            }
        )
    return {**graph, "nodes": nodes, "edges": edges}


def with_ranking(config: Config, graph: dict[str, Any] | None) -> dict[str, Any] | None:
    """A saved canvas drawn before the revenue ranking step existed, with at least one of the steps it
    ranks on it, gets the ranking card, fed by each of them (the report reads only that card's output).
    A canvas that already has the card, switched on or off, is left as it is: switch it off, not away."""
    if not graph:
        return graph
    nodes = list(graph.get("nodes", []))
    if PREFIX + "opportunities" in {n.get("type") for n in nodes}:
        return graph
    fed_by = {PREFIX + s for s in FED_BY["opportunities"]}
    feeders = [n for n in nodes if n.get("type") in fed_by and not n.get("off")]
    blocks = {s.id: s.block for s in catalog.usecase(config).steps if s.block}
    # The ROI step alone is the Promotion ROI area's whole flow, which has no ranking step; the other
    # three appear only in the Revenue opportunities area.
    if (
        not any(n.get("type") != PREFIX + "roi" for n in feeders)
        or "opportunities" not in blocks
    ):
        return graph
    manifest = load_block(ROOT / "blocks", str(blocks["opportunities"])).manifest
    ids = {n.get("id") for n in nodes}
    node_id = "opportunities" if "opportunities" not in ids else "opportunities-added"
    nodes.append(
        {
            "id": node_id,
            "type": PREFIX + "opportunities",
            "title": catalog.STEP_INFO.get("opportunities", ("", "opportunities"))[1],
            "description": _sentence(manifest.description),
            "x": max(n.get("x", 0) for n in feeders) + COLUMN_W,
            "y": min(n.get("y", 0) for n in feeders),
            "config": {},
        }
    )
    edges = list(graph.get("edges", []))
    edges += [
        {"id": f"e-{n['id']}-{node_id}", "from": n["id"], "to": node_id, "port": "out"}
        for n in feeders
    ]
    return {**graph, "nodes": nodes, "edges": edges}


def repaired(config: Config, graph: dict[str, Any] | None) -> dict[str, Any] | None:
    """A saved canvas brought up to the pipeline as it is now."""
    return with_prerequisites(config, with_ranking(config, with_second_opinion(graph)))


def with_insights(
    config: Config, graph: dict[str, Any] | None, offered: bool = False
) -> dict[str, Any] | None:
    return _with_insights(config, repaired(config, graph), offered)


def _with_insights(
    config: Config, graph: dict[str, Any] | None, offered: bool = False
) -> dict[str, Any] | None:
    """A saved canvas drawn before the insight steps existed gets their three cards, branching off
    the KPI step. A canvas that already has them, or has no KPI step, is returned as it is."""
    if (
        not graph or offered
    ):  # offered: the person has had the cards; what is drawn is what runs
        return graph
    nodes = list(graph.get("nodes", []))
    types = {n.get("type") for n in nodes}
    kpis = next(
        (n for n in nodes if n.get("type") == PREFIX + "kpis" and not n.get("off")),
        None,
    )
    wanted = [
        s
        for s in catalog.insight_steps()
        if s.block and PREFIX + s.id not in types and s.id != RECOMMEND
    ]
    if kpis is None or not wanted:
        return graph
    info = {s["id"]: s for s in catalog.flow_extensions(config)}
    edges = list(graph.get("edges", []))
    ids = {n.get("id") for n in nodes}
    previous = kpis["id"]
    x = max((n.get("x", 0) for n in nodes), default=0) + COLUMN_W
    for row, step in enumerate(wanted):
        node_id = step.id if step.id not in ids else f"{step.id}-insight"
        shown = info.get(step.id, {})
        nodes.append(
            {
                "id": node_id,
                "type": PREFIX + step.id,
                "title": shown.get("title", step.id),
                "description": _sentence(shown.get("description", "")),
                "x": x,
                "y": 40 + row * ROW_H,
                "config": {},
            }
        )
        edges.append(
            {
                "id": f"e-{previous}-{node_id}",
                "from": previous,
                "to": node_id,
                "port": "out",
            }
        )
        previous = node_id
    return {**graph, "nodes": nodes, "edges": edges}


def last_steps(graph: dict[str, Any]) -> list[str]:
    """The pipeline cards nothing in the pipeline follows: where the flow's figures are complete."""
    insight = {PREFIX + s for s in catalog.INSIGHT_IDS}
    cards = {
        n["id"]
        for n in graph.get("nodes", [])
        if str(n.get("type", "")).startswith(PREFIX)
        and n["type"] not in insight | {QUEUE}
        and not n.get("off")
    }
    going = {
        e["from"]
        for e in graph.get("edges", [])
        if e.get("from") in cards and e.get("to") in cards
    }
    return [
        n["id"] for n in graph["nodes"] if n["id"] in cards and n["id"] not in going
    ]


def with_recommendations(
    config: Config, graph: dict[str, Any] | None, offered: bool = False
) -> dict[str, Any] | None:
    """A saved canvas with the approved KPIs step, drawn before the AI recommendations existed, gets
    their card once. It follows the approved KPIs and the flow's last steps, whose figures it reads.
    offered: the person has had the card; what is drawn is what runs."""
    if not graph or offered:
        return graph
    nodes = list(graph.get("nodes", []))
    if any(n.get("type") == PREFIX + RECOMMEND for n in nodes):
        return graph
    approved = next(
        (n for n in nodes if n.get("type") == PREFIX + "approved" and not n.get("off")),
        None,
    )
    if approved is None:
        return graph
    shown = next(s for s in catalog.flow_extensions(config) if s["id"] == RECOMMEND)
    ids = {n.get("id") for n in nodes}
    node_id = RECOMMEND if RECOMMEND not in ids else f"{RECOMMEND}-insight"
    edges = list(graph.get("edges", []))
    edges += [
        {"id": f"e-{a}-{node_id}", "from": a, "to": node_id, "port": "out"}
        for a in [approved["id"], *last_steps(graph)]
    ]
    nodes.append(
        {
            "id": node_id,
            "type": PREFIX + RECOMMEND,
            "title": shown["title"],
            "description": _sentence(shown["description"]),
            "x": max(n.get("x", 0) for n in nodes) + COLUMN_W,
            "y": approved.get("y", 40),
            "config": {},
        }
    )
    return {**graph, "nodes": nodes, "edges": edges}


def canvas_of(
    config: Config, spec: dict[str, Any], graph: dict[str, Any] | None = None
) -> dict[str, Any] | None:
    """A use case's saved canvas (or `graph`, another one it keeps) as it runs and is shown: repaired,
    with the cards that did not exist when it was saved."""
    return with_recommendations(
        config,
        with_insights(
            config,
            graph if graph is not None else spec.get("graph"),
            bool(spec.get("insightsOffered")),
        ),
        bool(spec.get("recommendationsOffered")),
    )


def kpi_definitions() -> dict[str, list[dict[str, str]]]:
    """The KPI definitions as graph/ontology.yaml words them."""
    ontology = yaml.safe_load(ONTOLOGY.read_text("utf-8"))
    return {
        "report": [{"id": k, **v} for k, v in ontology["report_kpis"].items()],
        "run": [{"id": k, **v} for k, v in ontology["run_kpis"].items()],
        "areas": [{"id": k, **v} for k, v in ontology["area_kpis"].items()],
    }


def upstream(spec: Any) -> dict[str, list[str]]:
    """For each step, every step that must run before it, in run order. A step needs the
    steps whose output it reads (`$id.field` in its inputs), and so on back. Every step
    also needs `load`, because blocks read the clean tables it builds."""
    order = [s.id for s in spec.steps if s.block]
    direct = {
        s.id: {
            ref
            for value in s.inputs.values()
            if isinstance(value, str) and value.startswith("$")
            for ref in [value[1:].split(".")[0]]
        }
        for s in spec.steps
        if s.block
    }  # fmt: skip

    # A block can read a table another step builds without taking its output (the finding rules read
    # kpi.store_month_compliance, which the compliance step writes). The manifests say which.
    made: dict[str, str] = {}
    wants: dict[str, set[str]] = {}
    for step in spec.steps:
        if not step.block:
            continue
        manifest = load_block(ROOT / "blocks", step.block).manifest
        for table in manifest.writes:
            made.setdefault(str(table), step.id)
        wants[step.id] = {str(t) for t in manifest.data_needed}
    for step_id, tables in wants.items():
        for table in tables:
            maker = made.get(table)
            if maker and maker != step_id and order.index(maker) < order.index(step_id):
                direct[step_id].add(maker)

    def closure(step: str) -> set[str]:
        seen: set[str] = set()
        todo = [*direct.get(step, ()), *(["load"] if step != "load" else [])]
        while todo:
            found = todo.pop()
            if found not in seen and found != step:
                seen.add(found)
                todo.extend(direct.get(found, ()))
        return seen

    return {s: [o for o in order if o in closure(s)] for s in order}


def business_areas(
    blocks: list[dict[str, str]],
    needs: dict[str, list[str]] | None = None,
    made: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """The statement's two users, and the data each looks at. One use case and one
    pipeline: a subject area is a view of it, with its tables, steps and reports. The
    first subject area is the whole pipeline.

    A subject area lists the steps that make its figures (`blocks`) and, apart, the steps
    that must run before them (`needs`), worked out from how the steps are wired.

    `made`: the Business and Subject Areas a person added (see `made_areas`). Their subject
    areas list every block, to drag onto the canvas, and start from a small template."""
    names = {k["id"]: k["name"] for k in kpi_definitions()["areas"]}
    needs = needs or {}

    def subject(
        id_: str,
        name: str,
        tables: tuple[str, ...],
        kpis: tuple[str, ...],
        steps: tuple[str, ...],
        reports: tuple[str, ...],
        leave_out: tuple[str, ...] = (),
    ) -> dict[str, Any]:
        wanted = {PREFIX + s for s in steps}
        before = {s for step in steps for s in needs.get(step, [])} - set(steps)
        first = {PREFIX + s for s in before}
        skipped = {PREFIX + s for s in leave_out}
        return {
            "id": id_,
            "name": name,
            "goldTables": [f"raw.{t}" for t in tables],
            "kpis": [names.get(k, k) for k in kpis],
            "blocks": [
                b
                for b in blocks
                if (b["id"] in wanted if steps else b["id"] not in skipped)
            ],
            "needs": [b for b in blocks if b["id"] in first],
            "reports": [{"id": r, "title": REPORT_TITLES[r]} for r in reports],
        }

    # The statement's use case: only its own steps, no KPI suggestions, no business overview.
    statement = subject(
        STATEMENT_ID,
        "ShelfGuard Report",
        ("deductions", "visits", "sales_weekly", "stores", "retailers", "products"),
        (),
        STATEMENT_STEPS,
        SUBJECT_REPORTS[STATEMENT_ID],
    )
    statement.update(
        insights=False,
        overview=False,
        description=STATEMENT_ABOUT,
        problem=STATEMENT_PROBLEM,
    )
    areas: list[dict[str, Any]] = [
        {
            "id": AREA_ID,
            "name": "Commercial finance",
            "approverRole": APPROVER,
            "breakdowns": ["retailer", "reason"],
            "subjects": [
                statement,
                subject(
                    SUBJECT_ID, "Promotion deductions",
                    ("deductions", "visits", "sales_weekly", "stores"), KPIS,
                    (), SUBJECT_REPORTS["promotion-deductions"],
                    # The whole pipeline for deductions. The recovery forecast, the promotion ROI and
                    # the revenue opportunities steps have subject areas of their own, with their own reports.
                    leave_out=OPTIONAL_STEPS,
                ),
                subject(
                    "dispute-recovery", "Dispute recovery",
                    ("deductions", "retailers"),
                    ("disputes_filed", "amount_filed", "cases_waiting"),
                    ("route", "cap", "file", "rollback", "outcomes"),
                    SUBJECT_REPORTS["dispute-recovery"],
                ),
                subject(
                    "recovery-forecast", "Recovery forecast",
                    ("deductions", "visits", "agreements"),
                    ("recoverable_forecast", "cases_waiting"),
                    ("forecast",),
                    SUBJECT_REPORTS["recovery-forecast"],
                ),
                subject(
                    "promotion-roi", "Promotion ROI",
                    ("agreements", "sales_weekly", "visits", "stores"),
                    ("promo_roi", "missed_promo_revenue"),
                    ("roi",),
                    SUBJECT_REPORTS["promotion-roi"],
                ),
                subject(
                    "promotion-pass-through", "Promotion pass-through",
                    ("agreements", "sales_weekly", "products", "stores"),
                    ("pass_through", "not_passed_on"),
                    ("passthrough",),
                    SUBJECT_REPORTS["promotion-pass-through"],
                ),
                subject(
                    "revenue-opportunities", "Revenue opportunities",
                    ("deductions", "visits", "agreements", "sales_weekly", "stores"),
                    ("expected_recovery", "revenue_at_risk", "promo_roi"),
                    ("forecast", "roi", "anomaly", "visitplan", "score", "opportunities"),
                    SUBJECT_REPORTS["revenue-opportunities"],
                ),
            ],
        },
        {
            "id": KAM_AREA_ID,
            "name": "Key account management",
            "approverRole": ACCOUNT_MANAGER,
            "breakdowns": ["retailer", "mechanic"],
            "subjects": [
                subject(
                    "promotion-agreements", "Promotion agreements",
                    ("agreements", "retailers", "stores", "products"),
                    ("agreements", "amended_agreements"),
                    ("parse", "extract", "agreements"),
                    SUBJECT_REPORTS["promotion-agreements"],
                ),
                subject(
                    "store-execution", "Store execution",
                    ("visits", "stores"),
                    ("compliance",),
                    ("notes", "kpis"),
                    SUBJECT_REPORTS["store-execution"],
                ),
                subject(
                    "sales-performance", "Sales performance",
                    ("sales_weekly", "products", "stores"),
                    ("sales_lift",),
                    ("kpis",),
                    SUBJECT_REPORTS["sales-performance"],
                ),
                subject(
                    "promotion-reorder", "Promotion reorder",
                    ("agreements", "sales_weekly", "visits", "stores"),
                    ("promo_reorder",),
                    ("reorder",),
                    SUBJECT_REPORTS["promotion-reorder"],
                ),
            ],
        },
    ]  # fmt: skip
    for item in made or []:
        found = next((a for a in areas if a["id"] == item["area"]), None)
        if found is None:
            found = {
                "id": item["area"], "name": item["area_name"],
                "approverRole": item["user"] or "Analyst", "breakdowns": [],
                "subjects": [], "custom": True,
            }  # fmt: skip
            areas.append(found)
        if not item["key"]:  # a Business Area with no Subject Area yet
            continue
        one = subject(item["key"], item["name"], (), (), (), ())
        before = {s for step in MADE_STARTER for s in (needs or {}).get(step, [])}
        source = next(
            (
                s
                for a in areas
                for s in a["subjects"]
                if s["id"] == item.get("copied_from") and not s.get("custom")
            ),
            None,
        )
        if source is not None:  # a copy shows what the subject area it came from shows
            one.update(
                reports=source["reports"],
                overview=source.get("overview", True),
                insights=source.get("insights", True),
            )
        one.update(
            goldTables=list(item["tables"]),
            custom=True,
            description=item.get("description", ""),
            problem=item["problem"],
            starter=[
                PREFIX + s
                for s in dict.fromkeys(
                    (*sorted(before - set(MADE_STARTER)), *MADE_STARTER)
                )
            ],
        )
        found["subjects"].append(one)
    return areas


def made_areas(db: Session) -> list[dict[str, Any]]:
    """What people added under 'Add a Subject Area': new Business Areas, and Subject Areas of
    any Business Area. The statement's own areas are not listed here."""
    rows: list[dict[str, Any]] = []
    for area in db.scalars(select(BusinessArea).order_by(BusinessArea.id)):
        base = {"area": area.key, "area_name": area.name, "user": area.user_label}
        subjects = [
            sa
            for sa in db.scalars(
                select(SubjectArea)
                .where(SubjectArea.business_area_id == area.id)
                .order_by(SubjectArea.id)
            )
            if not sa.builtin
        ]
        if not area.builtin and not subjects:
            rows.append({**base, "key": "", "name": "", "tables": [], "problem": ""})
        rows.extend(
            {**base, "key": sa.key, "name": sa.name, "description": sa.description,
             "tables": list(sa.tables or []), "problem": sa.problem,
             "copied_from": sa.copied_from}
            for sa in subjects
        )  # fmt: skip
    return rows


def studio_catalog(
    db: Session, config: Config, use_case_id: int | None = None
) -> dict[str, Any]:
    flow = catalog.flow(db, config)
    spec = catalog.usecase(config)
    block_types: dict[str, dict[str, Any]] = {
        "trigger": {
            "kind": "trigger",
            "title": "Trigger",
            "description": "Starts a run",
            "fields": [
                {"key": "when", "label": "When it runs", "type": "select",
                 "options": list(SCHEDULES), "required": True,
                 "placeholder": "Choose a schedule"},
                {"key": "notify", "label": "Email these people", "type": "tags",
                 "placeholder": "name@company.com, then Enter",
                 "hint": "Told when a live run ends. Empty: no email. Not used when the flow "
                 "has an Email notify card: the card does the telling."},
                {"key": "notify_on", "label": "Email them", "type": "select",
                 "options": list(notify.WHEN), "placeholder": notify.WHEN[0]},
            ],
        },
        QUEUE: {
            "kind": "approval",
            "title": "Analyst queue",
            "description": "Held cases wait for a person: over the filing limit, no agreement, "
            "not enough evidence, or undecided. Filings within the limit never wait.",
            "fields": [
                {"key": "approver", "label": "Who decides", "type": "text",
                 "required": True, "placeholder": "Name or role"},
            ],
        },
    }  # fmt: skip
    outputs: dict[str, dict[str, list[str]]] = {}
    inputs: dict[str, dict[str, list[str]]] = {}
    subject_blocks = []
    for step in [*flow["steps"], *flow["extensions"]]:
        type_ = PREFIX + step["id"]
        kind = "ai" if step["kind"] in ("agent", "ai") else step["kind"]
        fields = [
            f
            for s in step["settings"]
            if s["key"] not in LOCKED_SETTINGS
            and (f := _field(s["key"], s["description"], s["default"])) is not None
        ]
        block_types[type_] = {
            "kind": kind,
            "title": step["title"],
            "description": _sentence(step["description"]),
            "fields": fields,
        }
        outputs[type_] = {
            o["name"]: [o["type"], o["description"]] for o in step["outputs"]
        }
        # What the block takes from other steps, so the canvas only connects steps whose
        # types fit (typed connections). Tables the block reads itself are not inputs.
        inputs[type_] = {
            i["name"]: [i["type"], i["description"]] for i in step["inputs"]
        }
        if not step["extension"]:  # the insight steps belong to no subject area's list
            subject_blocks.append(
                {
                    "id": type_,
                    "name": step["title"],
                    "type": {"ai": "ai", "check": "check"}.get(kind, "read"),
                    "description": _sentence(step["description"]),
                }
            )

    # Blocks that work in any use case (blocks/layers.yaml). Not part of this pipeline's
    # flow: they are offered in the library to add to any flow.
    core_types = []
    for block in catalog.core_blocks():
        type_ = CORE + block["block"]
        fields = [
            f
            for s in block["settings"]
            if (f := _field(s["key"], s["description"], s["default"])) is not None
        ]
        # An email card with nobody to tell writes nothing ("no email: no recipient"): say so on the card
        for f in fields:
            if block["block"] == "notify_email" and f["key"] == "recipients":
                f["required"] = True
                f["placeholder"] = "name@company.com, then Enter"
                f["hint"] = (
                    "Who the email is addressed to. Without one the card writes nothing. "
                    "Test runs are dry runs: they show what would be written; only a live run writes the file."
                )
        answers = any(o["name"] == "passed" for o in block["outputs"])
        block_types[type_] = {
            "kind": "check" if answers else "automated",
            "title": block["block"].replace("_", " ").capitalize(),
            "description": _sentence(block["description"]),
            "fields": fields,
        }
        core_types.append(type_)
        outputs[type_] = {
            o["name"]: [o["type"], o["description"]] for o in block["outputs"]
        }
        # Inputs a core block can take from any step: none are required, so it connects after any step.
        inputs[type_] = {}

    nodes: list[dict[str, Any]] = [
        {"id": "trigger", "type": "trigger", "column": 0, "row": 0,
         "config": {"when": "On demand"}}
    ]  # fmt: skip
    for column, ids in enumerate(COLUMNS, start=1):
        for row, step_id in enumerate(ids):
            nodes.append(
                {"id": step_id, "type": PREFIX + step_id, "column": column, "row": row,
                 "config": {}}
            )  # fmt: skip
    nodes.append(
        {"id": "queue", "type": QUEUE, "column": 3, "row": 1,
         "config": {"approver": APPROVER}}
    )  # fmt: skip
    placed = {n["id"] for n in nodes}
    order = [s.id for s in spec.steps if s.block and s.id in placed]
    # Optional steps branch off the last required one rather than following each other, so a
    # canvas without one of them (saved before it existed) never cuts another off the flow
    chain = ["trigger", *[s for s in order if s not in OPTIONAL_STEPS]]
    edges = [{"from": a, "to": b} for a, b in zip(chain, chain[1:], strict=False)]
    for s in order:
        if s not in OPTIONAL_STEPS:
            continue
        feeders = [f for f in FED_BY.get(s, ()) if f in order]
        for source in feeders or [chain[-1]]:
            edges.append({"from": source, "to": s})
    edges.append({"from": "route", "to": "queue"})
    # The insight steps branch off the KPI step: the semantic layer, then the proposals, then the
    # KPIs a person approved. They are not part of the filing path.
    insight = [s.id for s in catalog.insight_steps() if s.id in placed]
    for a, b in zip(["kpis", *insight], insight, strict=False):
        edges.append({"from": a, "to": b})
    # The recommendations read what the whole flow worked out, so they also follow its last steps
    fed = {f for s in order for f in FED_BY.get(s, ())}
    if RECOMMEND in insight:
        for s in [chain[-1], *(s for s in OPTIONAL_STEPS if s in order)]:
            if s not in fed:
                edges.append({"from": s, "to": RECOMMEND})
    graph = {
        "nodes": [
            {
                "id": n["id"],
                "type": n["type"],
                "title": block_types[n["type"]]["title"],
                "description": block_types[n["type"]]["description"],
                "x": n["column"] * COLUMN_W,
                "y": 40 + n["row"] * ROW_H,
                "config": n["config"],
            }
            for n in nodes
        ],
        "edges": [
            {"id": f"e-{e['from']}-{e['to']}", "port": "out", **e} for e in edges
        ],
    }

    dataset = dataset_for_use_case(db, use_case_id)
    areas = business_areas(subject_blocks, upstream(spec), made_areas(db))
    if dataset is not None:
        proposals = db.scalars(
            select(KpiProposalRow).where(
                KpiProposalRow.dataset_id == dataset.id,
                KpiProposalRow.status != "rejected",
            )
        )
        by_area: dict[str, list[str]] = {}
        for proposal in proposals:
            names = by_area.setdefault(proposal.area_key, [])
            if proposal.name not in names:
                names.append(proposal.name)
        for area in areas:
            for subject_area in area["subjects"]:
                if subject_area.get("custom"):
                    subject_area["kpis"] = by_area.get(
                        f"{area['id']}/{subject_area['id']}", []
                    )
    limit = dataset.filing_limit if dataset else None
    limit_text = f"INR {limit:,.0f}" if limit is not None else "the limit in meta.json"
    return {
        "industry": "CPG",
        "areas": areas,
        "blockTypes": block_types,
        "queueType": QUEUE,
        "coreTypes": core_types,
        # The semantic layer, the KPI proposals and the approved KPIs: offered in the library as their own group
        "insightTypes": [PREFIX + s.id for s in catalog.insight_steps() if s.block],
        "kinds": list(SUPPORTED_KINDS),
        # Steps the whole-pipeline canvas does not draw by default: each has a subject area of its own
        "optionalSteps": list(OPTIONAL_STEPS),
        "outputs": outputs,
        "inputs": inputs,
        "graph": graph,
        "useCase": {"title": TITLE, "goal": GOAL},
        "kpis": [{"id": k.lower().replace(" ", "_"), "title": k} for k in KPIS],
        "kpiDefinitions": kpi_definitions(),
        "intake": {
            "goal": GOAL,
            "action": "Writes an evidence pack to the outbox and records the dispute in the ledger",
            "changeLimit": f"A dispute is filed automatically only up to {limit_text}, and only "
            "when the finding is invalid or partial",
            "guardrails": [
                "A valid deduction is never filed",
                "Every filing cites its agreements",
                "Unclear cases go to the analyst",
                "Dispute packs stay on this machine",
            ],
            "rollback": "Withdraw the dispute in the ledger; each filing records how to undo it.",
        },
        "dataset": None
        if dataset is None
        else {
            "name": dataset.name,
            "asOf": dataset.as_of_date,
            "rows": dataset.row_counts,
            "limit": None if limit is None else float(limit),
        },
    }  # fmt: skip


# --- the canvas as the pipeline's configuration ---------------------------------------


def graph_problems(
    config: Config, graph: dict[str, Any] | None, *, full: bool = True
) -> list[str]:
    """What stops the canvas standing for the pipeline.

    full: every pipeline step must be on it and wired from the trigger, which a sandbox or
    live run needs (the results and the filing come from the whole pipeline). A test run
    of a smaller flow, such as one subject area's starter flow, only needs it to be sound.
    """
    if not graph:
        return ["the flow is empty"]
    try:
        canvas_flow.upload_dataset_id(graph)
    except ValueError as exc:
        return [str(exc)]
    on = {n.get("type") for n in graph.get("nodes", []) if not n.get("off")}
    missing = [
        s
        for s in pipeline_steps(config)
        if PREFIX + s not in on and s not in OPTIONAL_STEPS
    ]
    if missing and full:
        titles = ", ".join(catalog.STEP_INFO.get(s, ("", s))[1] for s in missing[:3])
        more = f" and {len(missing) - 3} more" if len(missing) > 3 else ""
        return [f"these steps are off or missing: {titles}{more}"]
    found = edge_problems(graph)
    if found:
        return found
    steps = [{"id": s} for s in pipeline_steps(config)]
    try:
        ran = {s["id"] for s in canvas_flow.flow_steps(steps, graph)}
    except ValueError as exc:
        return [str(exc)]
    if not full:
        return _smaller_flow_problems(config, graph, ran)
    # An optional step that is not on the canvas is no mistake in the drawing (a canvas saved
    # before the step existed has none). One that is drawn but not wired still is.
    cut = [
        s
        for s in pipeline_steps(config)
        if s not in ran and not (s in OPTIONAL_STEPS and PREFIX + s not in on)
    ]
    if cut and full:
        titles = ", ".join(catalog.STEP_INFO.get(s, ("", s))[1] for s in cut[:3])
        more = f" and {len(cut) - 3} more" if len(cut) > 3 else ""
        return [
            f"these steps are not connected to the flow from the trigger: {titles}{more}"
        ]
    return []


def _smaller_flow_problems(
    config: Config, graph: dict[str, Any], ran: set[str]
) -> list[str]:
    """A flow with fewer pipeline steps is fine. A step on the canvas that is switched off or
    not wired in, or left without the steps it reads from, is a mistake in the drawing."""

    def title(step_id: str) -> str:
        return catalog.STEP_INFO.get(step_id, ("", step_id))[1]

    known = set(pipeline_steps(config))
    for node in graph.get("nodes", []):
        kind = str(node.get("type", ""))
        step_id = kind.removeprefix(PREFIX)
        if not kind.startswith(PREFIX) or step_id not in known:
            continue
        if node.get("off"):
            return [f"“{title(step_id)}” is off or missing"]
        if step_id not in ran:
            return [f"“{title(step_id)}” is not connected to the flow from the trigger"]
    needs = upstream(catalog.usecase(config))
    for step_id in [s for s in needs if s in ran]:
        lost = [
            s
            for s in needs[step_id]
            if s not in ran and s not in FED_BY.get(step_id, ())
        ]
        if lost:
            return [
                f"“{title(step_id)}” needs “{title(lost[0])}”, which is off or missing"
            ]
    return []


def partial_flow(config: Config, graph: dict[str, Any] | None) -> bool:
    """A flow without every required pipeline step: it runs, but gives no findings and cannot file.
    The optional steps (the recovery forecast, the promotion ROI, the revenue opportunities steps) are not required."""
    if not graph:
        return False
    on = {n.get("type") for n in graph.get("nodes", []) if not n.get("off")}
    return any(
        PREFIX + s not in on for s in pipeline_steps(config) if s not in OPTIONAL_STEPS
    )


def edge_problems(graph: dict[str, Any]) -> list[str]:
    """Each connection fires on success, failure, completion, or yes / no after a check; the trigger only starts a run."""
    kinds = {n.get("id"): n.get("type") for n in graph.get("nodes", [])}
    # Blocks that answer a question (an output called passed): only their connections may fire on yes or no
    asks = {
        CORE + b["block"]
        for b in catalog.core_blocks()
        if any(o["name"] == "passed" for o in b["outputs"])
    }
    found = []
    for edge in graph.get("edges", []):
        port = edge.get("port", "out")
        if port not in EDGE_CONDITIONS:
            found.append(
                f"a connection fires on {port!r}: use one of {', '.join(EDGE_CONDITIONS)}"
            )
        elif port != "out" and kinds.get(edge.get("from")) == "trigger":
            found.append(
                "the trigger starts the run: its connections fire on success only"
            )
        elif (
            port != "out"
            and str(kinds.get(edge.get("from"), "")).startswith(PREFIX)
            and str(kinds.get(edge.get("to"), "")).startswith(PREFIX)
        ):
            found.append(
                "pipeline steps follow each other on success only: use an Email notify "
                "card for failure or completion"
            )
        elif port in ("yes", "no") and kinds.get(edge.get("from")) not in asks:
            found.append(
                "only a block that answers a question can fire a connection on yes or no"
            )
    return found


def graph_settings(
    config: Config, graph: dict[str, Any] | None
) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """The settings typed into the properties panel, checked against each block."""
    found: dict[str, dict[str, Any]] = {}
    problems: list[str] = []
    steps = {*pipeline_steps(config), RECOMMEND}
    for node in (graph or {}).get("nodes", []):
        type_ = str(node.get("type", ""))
        step_id = type_.removeprefix(PREFIX)
        if not type_.startswith(PREFIX) or step_id not in steps:
            continue
        values = {
            k: v
            for k, v in (node.get("config") or {}).items()
            if v not in (None, "", []) and k not in LOCKED_SETTINGS
        }
        if not values:
            continue
        try:
            found[step_id] = catalog.check_settings(config, step_id, values)
        except (LookupError, ValueError) as exc:
            title = catalog.STEP_INFO.get(step_id, ("", step_id))[1]
            problems.append(f"{title}: {str(exc).splitlines()[0]}")
    return found, problems


def schedule_of(graph: dict[str, Any] | None) -> str:
    for node in (graph or {}).get("nodes", []):
        if node.get("type") == "trigger":
            return str((node.get("config") or {}).get("when") or "")
    return ""


def due_slot(schedule: str, now: dt.datetime) -> dt.datetime | None:
    """The latest time at or before `now` the schedule asked for, or None."""
    seven = now.replace(hour=7, minute=0, second=0, microsecond=0)
    wanted: dict[str, Callable[[dt.datetime], bool]] = {
        "Every Monday, 07:00": lambda d: d.weekday() == 0,
        "Every weekday, 07:00": lambda d: d.weekday() < 5,
        "First of the month, 07:00": lambda d: d.day == 1,
    }
    match = wanted.get(schedule)
    if match is None:
        return None
    for back in range(32):
        slot = seven - dt.timedelta(days=back)
        if slot <= now and match(slot):
            return slot
    return None


# --- runs -----------------------------------------------------------------------------


def millis(value: dt.datetime | None) -> int:
    if value is None:
        return 0
    if value.tzinfo is None:  # SQLite drops the zone
        value = value.replace(tzinfo=dt.UTC)
    return int(value.timestamp() * 1000)


def test_run(db: Session, run: Run, number: int) -> dict[str, Any]:
    steps = {
        s.step_id: {"status": s.status, "ms": int(s.seconds * 1000), "error": s.error}
        for s in db.scalars(select(RunStep).where(RunStep.run_id == run.id))
    }
    return {
        "runId": run.id,
        "datasetId": run.dataset_id,
        "n": number,
        "startedAt": millis(run.created_at),
        "state": run.status,
        "stepsDone": run.steps_done,
        "current": run.current_step,
        "plan": run.progress.get("plan", []),
        "ended": run.progress.get("status", {}),
        "steps": steps,
        "ms": int(run.runtime_s * 1000),
        "errors": run.errors,
    }


def test_runs(
    db: Session, use_case_id: int | None, limit: int = 10
) -> list[dict[str, Any]]:
    """Newest first, numbered from this use case's first test run."""
    mine = (Run.mode == "test", Run.use_case_id == use_case_id)
    total = db.scalar(select(func.count()).select_from(Run).where(*mine)) or 0
    runs = db.scalars(select(Run).where(*mine).order_by(Run.id.desc()).limit(limit))
    return [test_run(db, run, total - i) for i, run in enumerate(runs)]


def _count(summary: dict[str, Any], route: str) -> tuple[int, float]:
    for group in summary.get("by_route", []):
        if group["key"] == route:
            return group["count"], group["disputable"]
    return 0, 0.0


def inr(value: float | Decimal) -> str:
    """Rupees with Indian digit grouping."""
    whole = f"{round(float(value)):d}"
    head, tail = whole[:-3], whole[-3:]
    groups: list[str] = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    return "₹" + ",".join([*([head] if head else []), *groups, tail])


def scheduled_runs(
    db: Session, use_case_id: int | None, mode: str, limit: int = 6
) -> list[dict[str, Any]]:
    """Sandbox and live runs: what each one filed (or would) and held."""
    datasets = {d.id: d for d in db.scalars(select(Dataset))}
    rows = []
    for run in db.scalars(
        select(Run)
        .where(Run.mode == mode, Run.use_case_id == use_case_id)
        .order_by(Run.id.desc())
        .limit(limit)
    ):
        dataset = datasets.get(run.dataset_id)
        filed, amount = _count(run.summary, "auto_filed")
        held, _ = _count(run.summary, "analyst")
        if run.status in ("queued", "running"):
            status, note = (
                "waiting",
                f"Running: step {run.steps_done} of {run.steps_total}",
            )
        elif run.status != "ok":
            status, note = "held", "; ".join(run.errors)[:200] or "The run failed"
        else:
            status = "waiting" if held else "passed"
            if mode == "live":
                packs = run.summary.get("packs_written", 0)
                note = f"{packs} new disputes filed; {held} held for the analyst"
            else:
                note = f"Would file {filed} ({inr(amount)}); {held} would go to the analyst"
        slot = run.created_at
        if mode == "sandbox" and dataset and dataset.as_of_date:
            slot = dt.datetime.fromisoformat(dataset.as_of_date).replace(tzinfo=dt.UTC)
            note = f"{dataset.name}: {note}"
        rows.append(
            {
                "id": str(run.id),
                "slot": millis(slot),
                "status": status,
                "ms": int(run.runtime_s * 1000),
                "note": note,
            }
        )
    return rows


# --- the report -----------------------------------------------------------------------


def _bucket(period: str, day: dt.date) -> tuple[tuple[int, int], str]:
    if period == "week":
        year, week, _ = day.isocalendar()
        return (year, week), f"W{week:02d}"
    if period == "month":
        return (day.year, day.month), day.strftime("%b")
    quarter = (day.month - 1) // 3 + 1
    return (day.year, quarter), f"Q{quarter} ’{day.year % 100}"


def _ends(period: str, day: dt.date) -> dt.date:
    """The last day of the bucket `day` falls in."""
    if period == "week":
        return day + dt.timedelta(days=6 - day.weekday())
    month = day.month if period == "month" else (day.month - 1) // 3 * 3 + 3
    after = dt.date(day.year + month // 12, month % 12 + 1, 1)
    return after - dt.timedelta(days=1)


def _measure(findings: list[RunFinding]) -> list[float]:
    """The four KPIs of KPIS, for one set of findings."""
    return [
        float(sum((f.amount_deducted for f in findings), Decimal(0))),
        float(sum((f.disputable_amount for f in findings), Decimal(0))),
        float(sum(1 for f in findings if f.route == "auto_filed")),
        float(sum(1 for f in findings if f.route == "analyst")),
    ]


def _breakdown(
    by: str,
    now: list[RunFinding],
    before: list[RunFinding],
    key: Callable[[RunFinding], str],
) -> dict[str, Any]:
    def totals(items: list[RunFinding]) -> dict[str, float]:
        out: dict[str, float] = {}
        for item in items:
            if name := key(item):
                out[name] = out.get(name, 0.0) + float(item.disputable_amount)
        return out

    current, previous = totals(now), totals(before)
    top = sorted(current.items(), key=lambda kv: -kv[1])[:5]
    return {
        "by": by,
        "kpi": KPIS[1],
        "rows": [
            {"label": name, "value": value, "before": previous.get(name, 0.0)}
            for name, value in top
            if value > 0
        ],
    }


def _periods(
    findings: list[RunFinding], retailers: dict[str, str], as_of: dt.date
) -> dict[str, Any]:
    """By the date deducted. A period still running at `as_of` is left out: it would
    read as a fall that has not happened."""
    out = {}
    for period, points in (("week", 12), ("month", 12), ("quarter", 8)):
        buckets: dict[tuple[int, int], tuple[str, list[RunFinding]]] = {}
        for item in findings:
            if _ends(period, item.deducted_on) > as_of:
                continue
            key, label = _bucket(period, item.deducted_on)
            buckets.setdefault(key, (label, []))[1].append(item)
        ordered = [buckets[k] for k in sorted(buckets)]
        if not ordered:
            continue
        values = [_measure(items) for _, items in ordered]
        shown = range(max(0, len(ordered) - points), len(ordered))
        latest = ordered[-1][1]
        earlier = ordered[-2][1] if len(ordered) > 1 else []
        out[period] = {
            # The names the series are in, so the screen never has to guess which KPI is which
            "kpis": list(KPIS),
            "labels": [ordered[i][0] for i in shown],
            "series": [[values[i][k] for i in shown] for k in range(len(KPIS))],
            "compare": [
                [values[max(i - 1, 0)][k] for i in shown] for k in range(len(KPIS))
            ],
            "breakdowns": [
                b
                for b in (
                    _breakdown(
                        "retailer", latest, earlier,
                        lambda f: retailers.get(f.retailer_id, f.retailer_id),
                    ),
                    _breakdown(
                        "reason", latest, earlier,
                        lambda f: f.reason.replace("_", " "),
                    ),
                )
                if b["rows"]
            ],
        }  # fmt: skip
    return out


_RETAILER_NAMES: dict[tuple[str, float], dict[str, str]] = {}


def _retailers(config: Config, dataset: Dataset) -> dict[str, str]:
    """Retailer names of a data folder, read once per version of the file."""
    path = catalog.dataset_dir(config, dataset) / "retailers.csv"
    if not path.is_file():
        return {}
    key = (str(path), path.stat().st_mtime)
    if key not in _RETAILER_NAMES:
        with path.open(encoding="utf-8", newline="") as handle:
            _RETAILER_NAMES[key] = {
                r["retailer_id"]: r["name"] for r in csv.DictReader(handle)
            }
    return dict(_RETAILER_NAMES[key])


HELD = {
    "OVER_LIMIT": "over the filing limit",
    "NO_AGREEMENT": "no agreement found",
    "INSUFFICIENT_EVIDENCE": "not enough store visits",
    "MATCH_UNCLEAR": "the agreement is unclear",
    "TERMS_NEEDS_REVIEW": "the agreement's terms need review",
    "AGENT_CAP": "over the agent's case cap",
    "AGENT_UNDECIDED": "the agent could not decide",
    "MODEL_ERROR": "the model could not be reached",
    "EVIDENCE_CHECK_FAILED": "a citation did not check out",
    "PER_RUN_CAP": "over the filings allowed per run",
}


def _decision(case: Case, finding: RunFinding, retailer: str) -> dict[str, Any]:
    why = HELD.get(
        case.exception, case.exception.replace("_", " ") or "held for review"
    )
    can_file = case.finding in ("invalid", "partial") and case.disputable_amount > 0
    cited = ", ".join(finding.agreement_ids) or "no agreement"
    reason = case.reason.replace("_", " ") or case.finding.replace("_", " ")
    return {
        "id": str(case.id),
        "version": case.version,
        "title": (
            f"Dispute {inr(case.disputable_amount)} from {retailer} ({case.deduction_id})"
            if can_file
            else f"Review {inr(case.amount_deducted)} from {retailer} ({case.deduction_id})"
        ),
        "detail": f"{reason} · {cited} · {case.month} · held: {why}",
        "impact": f"deducted {inr(case.amount_deducted)}",
        "primary": "Approve" if can_file else "Ask for information",
        "secondary": "Reject" if can_file else "Accept deduction",
        "actions": ["file_dispute", "accept_deduction"]
        if can_file
        else ["request_info", "accept_deduction"],
    }  # fmt: skip


def _queue_line(case: Case, retailer: str) -> dict[str, Any]:
    """One waiting case, short enough to list them all."""
    can_file = case.finding in ("invalid", "partial") and case.disputable_amount > 0
    return {
        "id": case.deduction_id,
        "retailer": retailer,
        "month": case.month,
        "decision": "Dispute" if can_file else "Review",
        "amount": inr(case.disputable_amount if can_file else case.amount_deducted),
        "held": HELD.get(
            case.exception, case.exception.replace("_", " ") or "held for review"
        ),
    }


def canvas_signature(graph: dict[str, Any] | None) -> str:
    """The execution relevant part of a saved canvas, excluding layout and labels."""
    graph = graph or {}
    shape = {
        "nodes": sorted(
            (
                {
                    "id": n.get("id"),
                    "type": n.get("type"),
                    "off": bool(n.get("off")),
                    "config": n.get("config") or {},
                }
                for n in graph.get("nodes", [])
            ),
            key=lambda n: str(n["id"]),
        ),
        "edges": sorted(
            (
                {"from": e.get("from"), "to": e.get("to"), "port": e.get("port", "out")}
                for e in graph.get("edges", [])
            ),
            key=lambda e: (str(e["from"]), str(e["to"]), str(e["port"])),
        ),
    }
    return hashlib.sha256(json.dumps(shape, sort_keys=True).encode()).hexdigest()


def latest_good_run(
    db: Session, dataset_id: int, use_case_id: int | None
) -> Run | None:
    """The newest completed run for the selected Subject Area and dataset.

    A run of exactly this canvas comes first. When the canvas changed since (a card moved
    to a new setting, a card the service added on load, a restart that repaired it), the
    newest run of the same Subject Area is used, so the report keeps its figures until the
    next run; `good_run` also says which of the two it is. Another Subject Area's run
    is never used.
    """
    run, _current = good_run(db, dataset_id, use_case_id)
    return run


def good_run(
    db: Session, dataset_id: int, use_case_id: int | None
) -> tuple[Run | None, bool]:
    """The run the report reads, and whether it is of the canvas as it is now."""
    good = select(Run).where(
        Run.dataset_id == dataset_id,
        Run.status == "ok",
        Run.use_case_id == use_case_id,
        Run.mode != "step",
    )
    if use_case_id is None:
        return db.scalars(good.order_by(Run.id.desc()).limit(1)).first(), True
    use_case = db.get(UseCase, use_case_id)
    spec = use_case.spec if use_case else {}
    subject = (spec.get("subjects") or [None])[0]
    area = spec.get("area")
    if not subject:
        return None, False
    own = db.scalar(
        select(SubjectArea)
        .join(BusinessArea)
        .where(
            BusinessArea.key == area,
            SubjectArea.key == subject,
            SubjectArea.builtin.is_(False),
        )
    )
    graph = spec.get("graph") or {}
    signature = canvas_signature(graph)
    nodes = {str(n.get("id")): n for n in graph.get("nodes", []) if not n.get("off")}
    edges = [
        e
        for e in graph.get("edges", [])
        if e.get("from") in nodes and e.get("to") in nodes
    ]
    reached = {ident for ident, node in nodes.items() if node.get("type") == "trigger"}
    changed = True
    while changed:
        before = len(reached)
        reached.update(e["to"] for e in edges if e["from"] in reached)
        changed = len(reached) != before
    expected = {
        str(node["type"])[len(PREFIX) :]
        for ident, node in nodes.items()
        if ident in reached
        and str(node.get("type", "")).startswith(PREFIX)
        and node["type"] != QUEUE
    }
    earlier: Run | None = None
    for run in db.scalars(good.order_by(Run.id.desc()).limit(100)):
        saved = run.progress or {}
        if "subject" in saved:
            if saved.get("subject") == subject and saved.get("area") == area:
                if saved.get("canvasSignature") == signature:
                    return run, True
                earlier = earlier or run
        elif (
            own is None
            and saved.get("plan")
            and expected
            == {step for step in saved["plan"] if not step.startswith(CORE)}
        ):
            # Old runs have no Subject Area snapshot. Only a built-in area's
            # matching pipeline can safely reuse one.
            return run, True
        elif own is None and not saved.get("plan") and expected:
            # Old installations did not store a plan. Keep their built-in
            # reports until a new run records the canvas signature.
            return run, True
    return earlier, False


def runs_step(config: Config, graph: dict[str, Any] | None, step: str) -> bool:
    """Whether a run of this canvas reaches the step: its card is drawn, on and connected."""
    if not graph:
        return True  # no canvas: the whole flow runs
    try:
        reached = canvas_flow.flow_steps(
            [{"id": s} for s in all_step_ids(config)], graph, until=step
        )
    except ValueError:  # the drawing loops back on itself
        return False
    return step in {s["id"] for s in reached}


def shown_advice(
    db: Session, config: Config, use_case_id: int | None
) -> list[RecommendationRow]:
    """The recommendations the report may show: only while the canvas runs their step, and only from
    the run the report reads or a newer one ("Get new recommendations"). A run without the step
    leaves older advice behind, which no longer belongs to the figures shown."""
    dataset = dataset_for_use_case(db, use_case_id)
    use_case = db.get(UseCase, use_case_id) if use_case_id is not None else None
    if dataset is None or use_case is None:
        return []
    if not runs_step(config, canvas_of(config, use_case.spec), RECOMMEND):
        return []
    read = latest_good_run(db, dataset.id, use_case_id)
    since = read.id if read is not None else 0
    return [
        r
        for r in insights.saved_advice(db, dataset.id, use_case_id)
        if r.run_id is not None and r.run_id >= since
    ]


# Waiting-for-approval boxes shown at once: 7 rows of 3, so the grid has no empty place
WAITING_BOXES = 21
# Every waiting case in one line each, for the Assistant; `waiting` still gives the full count
QUEUE_LINES = 100


def report(db: Session, config: Config, use_case_id: int | None) -> dict[str, Any]:
    dataset = dataset_for_use_case(db, use_case_id)
    empty: dict[str, Any] = {
        "source": None, "periods": {}, "narrative": [], "decisions": [], "waiting": 0,
        "queue": [],
    }  # fmt: skip
    if dataset is None:
        return empty
    run, current = good_run(db, dataset.id, use_case_id)
    if run is None:
        return empty
    findings = list(db.scalars(select(RunFinding).where(RunFinding.run_id == run.id)))
    retailers = _retailers(config, dataset)

    open_cases = select(Case).where(
        Case.dataset_id == dataset.id, Case.status.in_(("open", "in_review"))
    )
    waiting = db.scalar(select(func.count()).select_from(open_cases.subquery())) or 0
    decisions: list[dict[str, Any]] = []
    queue: list[dict[str, Any]] = []
    for case in db.scalars(
        open_cases.order_by(
            Case.disputable_amount.desc(), Case.amount_deducted.desc(), Case.id
        ).limit(QUEUE_LINES)
    ):
        name = retailers.get(case.retailer_id, case.retailer_id)
        queue.append(_queue_line(case, name))
        if len(decisions) < WAITING_BOXES:
            finding = db.get(RunFinding, case.finding_id)
            if finding is not None:
                decisions.append(_decision(case, finding, name))

    summary = run.summary
    filed, amount = _count(summary, "auto_filed")
    held, _ = _count(summary, "analyst")
    ledger = db.execute(
        select(func.count(), func.coalesce(func.sum(Dispute.amount), 0))
        .join(Case, Case.id == Dispute.case_id)
        .where(Case.dataset_id == dataset.id)
    ).one()
    narrative = [
        f"{summary.get('deductions', 0)} deductions worth {inr(summary.get('deducted', 0))} "
        f"were checked; {inr(summary.get('disputable', 0))} was not earned.",
        f"{filed} disputes ({inr(amount)}) are within the filing limit and "
        f"{held} cases go to the analyst.",
    ]  # fmt: skip
    if ledger[0]:
        narrative.append(
            f"The ledger holds {ledger[0]} disputes worth {inr(ledger[1])}; "
            f"{waiting} cases are waiting for a person."
        )
    else:
        narrative.append(
            "Nothing has been filed yet: go live to file and open the queue."
        )
    return {
        "source": {
            "runId": run.id,
            "mode": run.mode,
            "dataset": dataset.name,
            "at": millis(run.finished_at),
            # False: the canvas changed since this run; the figures are the last ones
            "current": current,
        },
        "periods": _periods(
            findings,
            retailers,
            dt.date.fromisoformat(dataset.as_of_date)
            if dataset.as_of_date
            else dt.date.today(),
        ),
        "narrative": narrative,
        "decisions": decisions,
        "waiting": waiting,
        "queue": queue,
    }


def notices(
    db: Session,
    config: Config,
    use_case: UseCase | None,
    data: dict[str, Any] | None = None,
) -> list[dict[str, str]]:
    """`data`: the use case's report when the caller has it already (it is not cheap)."""
    use_case_id = use_case.id if use_case else None
    if data is None:
        data = report(db, config, use_case_id)
    out = []
    if data["waiting"]:
        out.append(
            {"id": f"queue-{data['waiting']}", "badge": "Queue",
             "title": f"{data['waiting']} cases wait for a person",
             "text": "Open Report to decide them.", "pattern": "grid"}
        )  # fmt: skip
    run = db.scalars(
        select(Run)
        .where(Run.use_case_id == use_case_id, Run.mode != "step")
        .order_by(Run.id.desc())
        .limit(1)
    ).first()
    if run is not None and run.status in ("ok", "failed"):
        ok = run.status == "ok"
        out.append(
            {"id": f"run-{run.id}", "badge": "Run",
             "title": f"The latest {run.mode} run {'finished' if ok else 'failed'}",
             "text": data["narrative"][0] if ok and data["narrative"] else "; ".join(run.errors)[:160],
             "pattern": "rays"}
        )  # fmt: skip
    if use_case is not None and not use_case.owner.strip():
        out.append(
            {"id": "owner", "badge": "Spec", "title": "The use case has no owner",
             "text": "Add one before it can go live.", "pattern": "orbit"}
        )  # fmt: skip
    return out


# --- the rail's pages -----------------------------------------------------------------


def dataset_for_use_case(db: Session, use_case_id: int | None) -> Dataset | None:
    """Data shown and run for one canvas; the app's active local data is the fallback."""
    app = app_config(db)
    dataset = db.get(Dataset, app.active_dataset_id) if app.active_dataset_id else None
    use_case = db.get(UseCase, use_case_id) if use_case_id else None
    try:
        attached = (
            canvas_flow.upload_dataset_id(use_case.spec.get("graph"))
            if use_case
            else None
        )
    except ValueError:
        # A connected Upload file card awaiting files must not silently show local data.
        return None
    if attached is not None:
        uploaded = db.get(Dataset, attached)
        return uploaded if uploaded and uploaded.available else None
    return dataset


def dataset_info(db: Session, use_case_id: int | None = None) -> dict[str, Any] | None:
    dataset = dataset_for_use_case(db, use_case_id)
    if dataset is None:
        return None
    limit = dataset.filing_limit
    return {
        "id": dataset.id,
        "name": dataset.name,
        "asOf": dataset.as_of_date,
        "rows": dataset.row_counts,
        "limit": None if limit is None else float(limit),
    }


def latest_run(db: Session, use_case_id: int | None) -> dict[str, Any] | None:
    """The newest run of any kind: what the screens report progress on."""
    run = db.scalars(
        select(Run)
        .where(Run.use_case_id == use_case_id)
        .order_by(Run.id.desc())
        .limit(1)
    ).first()
    return None if run is None else run_line(run)


def run_line(run: Run) -> dict[str, Any]:
    filed, amount = _count(run.summary, "auto_filed")
    held, _ = _count(run.summary, "analyst")
    return {
        "plan": run.progress.get("plan", []),
        "ended": run.progress.get("status", {}),
        "id": run.id,
        "mode": run.mode,
        "state": run.status,
        "at": millis(run.created_at),
        "ms": int(run.runtime_s * 1000),
        "stepsDone": run.steps_done,
        "stepsTotal": run.steps_total,
        "current": run.current_step,
        "untilStep": run.until_step,
        "errors": run.errors,
        "deductions": run.summary.get("deductions", 0),
        "wouldFile": filed,
        "wouldFileAmount": amount,
        "filed": run.summary.get("packs_written", 0),
        "held": held,
        "modelCalls": run.model_calls,
        "costUsd": float(run.cost_usd),
        "inputTokens": run.input_tokens,
        "outputTokens": run.output_tokens,
        "priceIn": float(run.price_in_per_mtok),
        "priceOut": float(run.price_out_per_mtok),
        "priceIsPlaceholder": run.price_is_placeholder,
        "model": run.model,
    }


def use_case_list(db: Session) -> list[dict[str, Any]]:
    out = []
    for item in db.scalars(select(UseCase).order_by(UseCase.id)):
        spec = item.spec
        last = db.scalars(
            select(Run)
            .where(Run.use_case_id == item.id, Run.mode != "step")
            .order_by(Run.id.desc())
            .limit(1)
        ).first()
        out.append(
            {
                "id": item.id,
                "name": item.name or "Untitled use case",
                "owner": item.owner,
                "kind": str(spec.get("kind", "")),
                "area": str(spec.get("area") or ""),
                "subjects": [str(x) for x in spec.get("subjects") or []],
                "stage": str(spec.get("stage", "draft")),
                "paused": bool(spec.get("paused", False)),
                "schedule": schedule_of(spec.get("graph")),
                "createdAt": millis(item.created_at),
                "last": None if last is None else run_line(last),
            }
        )
    return out


def step_detail(db: Session, use_case_id: int, step_id: str) -> dict[str, Any] | None:
    """What one step did the last time it ran for this use case."""
    row = db.execute(
        select(RunStep, Run)
        .join(Run, Run.id == RunStep.run_id)
        .where(Run.use_case_id == use_case_id, RunStep.step_id == step_id)
        .order_by(Run.id.desc())
        .limit(1)
    ).first()
    if row is None:
        return None
    step, run = row
    return {
        "run": run_line(run),
        "status": step.status,
        "seconds": step.seconds,
        "modelCalls": step.model_calls,
        "costUsd": float(step.cost_usd),
        "inputTokens": step.input_tokens,
        "outputTokens": step.output_tokens,
        "reads": step.reads,
        "writes": step.writes[:20],
        "writeCount": len(step.writes),
        "notes": step.notes,
        "decisions": step.decisions[:50],
        "decisionCount": step.decision_count,
        "error": step.error,
        "output": step.output,
    }


def table_preview(
    db: Session, config: Config, name: str, limit: int = 5
) -> dict[str, Any] | None:
    """The first rows of one table of the active dataset. Only the listed tables."""
    app = app_config(db)
    dataset = db.get(Dataset, app.active_dataset_id) if app.active_dataset_id else None
    if dataset is None or name not in dataset.row_counts:
        return None
    if name == "agreements":
        folder = catalog.dataset_dir(config, dataset) / "agreements"
        files = sorted(folder.glob("*.md"))[:limit]
        return {
            "name": name,
            "total": dataset.row_counts[name],
            "columns": ["file", "text"],
            "rows": [
                {"file": f.name, "text": f.read_text("utf-8")[:300]} for f in files
            ],
        }
    path = catalog.dataset_dir(config, dataset) / f"{name}.csv"
    if not path.is_file():
        return None
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        rows = [row for _, row in zip(range(limit), reader, strict=False)]
        columns = list(reader.fieldnames or [])
    return {
        "name": name,
        "total": dataset.row_counts[name],
        "columns": columns,
        "rows": rows,
    }


def monitor(db: Session, with_audit: bool) -> dict[str, Any]:
    names = {u.id: u.name for u in db.scalars(select(User))}
    cases = {u.id: u.name for u in db.scalars(select(UseCase))}
    runs = [
        {**run_line(r), "useCase": cases.get(r.use_case_id or 0, ""),
         "by": names.get(r.requested_by or 0, "schedule")}
        for r in db.scalars(select(Run).order_by(Run.id.desc()).limit(30))
    ]  # fmt: skip
    notes = [
        {"id": n.id, "at": millis(n.at), "to": n.recipients, "subject": n.subject,
         "status": n.status, "detail": n.detail, "file": n.file}
        for n in db.scalars(
            select(Notification).order_by(Notification.id.desc()).limit(20)
        )
    ]  # fmt: skip
    audit_rows = [
        {"id": a.id, "at": millis(a.at), "by": names.get(a.user_id or 0, "system"),
         "action": a.action, "entity": f"{a.entity} {a.entity_id}".strip()}
        for a in db.scalars(
            select(AuditEntry).order_by(AuditEntry.id.desc()).limit(40)
        )
    ] if with_audit else []  # fmt: skip
    return {"runs": runs, "notifications": notes, "audit": audit_rows}


def configure(db: Session, config: Config, is_admin: bool) -> dict[str, Any]:
    """How this installation is set up. Never a password or a key."""
    app = app_config(db)
    email = config.email
    provider = os.environ.get("MODEL_PROVIDER", "").strip()
    return {
        "datasets": [
            {
                "id": d.id,
                "name": d.name,
                "asOf": d.as_of_date,
                "rows": d.row_counts,
                "seed": d.seed,
                # One kept before the required files were listed is too old to show
                "quality": d.quality if "files" in (d.quality or {}) else None,
                "limit": None if d.filing_limit is None else float(d.filing_limit),
                "active": d.id == app.active_dataset_id,
            }
            for d in db.scalars(select(Dataset).order_by(Dataset.name))
            if d.available
        ],  # fmt: skip
        "qualityPlan": quality.plan(),
        "model": f"{provider}:{os.environ.get('MODEL_ID', '')}" if provider else "",
        "email": {
            "mode": email.mode,
            "host": email.host,
            "port": email.port,
            "sender": email.sender,
            "allow": list(email.allow),
            "hasPassword": bool(email.password),
        },
        "signIn": config.sign_in,
        "users": [
            {"name": u.name, "email": u.email, "role": u.role, "active": u.active}
            for u in db.scalars(select(User).order_by(User.id))
        ]
        if is_admin
        else [],
    }
