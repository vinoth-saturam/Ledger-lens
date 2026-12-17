"""Which tables stand behind each report, read from the pipeline itself.

The chain of steps is usecase.yaml's, and what a step reads and writes is its block's manifest's, so the picture follows
the code: nothing here is a list to keep up to date by hand. A report belongs to a Subject Area and reads its tables.
"""

from __future__ import annotations

import re
from functools import cache
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from service import canvas_flow, catalog, insights, studio
from service.config import ROOT, Config
from service.models import Dataset, Run, UseCase
from usecase.run import load_block

# The agreement files are documents, not a table; they are drawn with the raw tables
DOCUMENTS = "raw.agreements"
TABLE = re.compile(r"^(clean|kpi)\.[a-z_]+$")
# The agent may look anything up for an unclear case; drawn, it would link every table to every report
LOOKS_AROUND = "review_unclear_cases"
# The step each report is built from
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
    "passthrough": "passthrough",
    "opportunities": "opportunities",
    # The statement's own report: the run's results and the checks behind the pass test
    "results": "route",
    "validation": "verify",
}


@cache
def _steps(
    config: Config,
) -> tuple[dict[str, set[str]], dict[str, set[str]], dict[str, str]]:
    """(step -> the steps it takes data from, step -> what it reads, KPI table -> the step that builds it)."""
    parents: dict[str, set[str]] = {}
    reads: dict[str, set[str]] = {}
    built: dict[str, str] = {}
    for step in catalog.usecase(config).steps:
        if not step.block:
            continue
        manifest = load_block(ROOT / "blocks", step.block).manifest
        parents[step.id] = set(re.findall(r"\$(\w+)", str(step.inputs)))
        needed = set(manifest.data_needed)
        if step.block == LOOKS_AROUND:
            reads[step.id] = set()
        elif any(item.startswith("documents agreements") for item in needed):
            # Reading the agreements also looks up names; what the reader wants to see is the files
            reads[step.id] = {DOCUMENTS}
        else:
            reads[step.id] = {t for t in needed if TABLE.match(t)}
        for table in manifest.writes:
            if table.startswith("kpi.") and TABLE.match(table):
                built.setdefault(table, step.id)
    return parents, reads, built


def built_by(config: Config) -> dict[str, str]:
    """KPI table -> the step that builds it; the agreements' terms in force count as one."""
    return {**_steps(config)[2], insights.AGREEMENTS: REPORT_STEP["agreements"]}


def feed(
    config: Config, graph: dict[str, Any], step: str, tables: set[str]
) -> dict[str, Any]:
    """The canvas with the cards that build `tables` also leading to `step`, so that a run up to
    that step makes them. Only cards that are drawn count; one that comes after the step is left."""
    known = set(studio.all_step_ids(config))
    cards = {
        canvas_flow.step_of(n, known): n["id"]
        for n in graph.get("nodes", [])
        if not n.get("off")
    }
    edges = list(graph.get("edges", []))
    target = cards.get(step)
    if target is None:
        return graph
    builders = {by for table, by in built_by(config).items() if table in tables}
    for maker in sorted(builders & {s for s in cards if s}):
        source = cards[maker]
        if any(e.get("from") == source and e.get("to") == target for e in edges):
            continue
        more = [
            *edges,
            {"id": f"feed-{source}", "from": source, "to": target, "port": "out"},
        ]
        try:
            canvas_flow.flow_steps([{"id": s} for s in known], {**graph, "edges": more})
        except ValueError:  # it would loop: that card comes after the step
            continue
        edges = more
    return {**graph, "edges": edges}


def _behind(step: str, parents: dict[str, set[str]]) -> set[str]:
    """The step and every step before it."""
    found: set[str] = set()
    todo = [step]
    while todo:
        one = todo.pop()
        if one not in found:
            found.add(one)
            todo += parents.get(one, set())
    return found


@cache
def table_sources(config: Config) -> dict[str, dict[str, Any]]:
    """KPI table -> the step that builds it and the tables it is built from, each named once: a table already behind
    another one in the list is left out."""
    parents, reads, built = _steps(config)
    full = {
        table: {t for s in _behind(step, parents) for t in reads.get(s, set())}
        - {t for t, by in built.items() if by == step}
        for table, step in built.items()
    }
    out = {}
    for table, step in built.items():
        # What the step reads itself always shows; of what came before it, only the nearest
        near = {
            t
            for t in full[table]
            if t in reads[step]
            or not any(t in full.get(o, set()) for o in full[table] if o != t)
        }
        out[table] = {"step": catalog.STEP_INFO[step][1], "from": sorted(near)}
    return out


def report_sources(
    db: Session, config: Config, dataset: Dataset | None
) -> dict[str, Any]:
    sources = table_sources(config)
    parents, reads, _ = _steps(config)
    runs: list[tuple[Run, set[str], str]] = []
    if dataset is not None:
        for run in db.scalars(
            select(Run)
            .where(Run.dataset_id == dataset.id, Run.status == "ok", Run.mode != "step")
            .order_by(Run.id.desc())
            .limit(50)
        ):
            use_case = db.get(UseCase, run.use_case_id) if run.use_case_id else None
            spec = (use_case.spec if use_case else None) or {}
            subject = f"{spec.get('area')}/{(spec.get('subjects') or [None])[0]}"
            runs.append((run, set((run.progress or {}).get("plan", [])), subject))
    out = []
    for area in insights.area_tree(db):
        for subject in area["subjects"]:
            key = f"{area['key']}/{subject['key']}"
            own = studio.SUBJECT_REPORTS.get(subject["key"], ())
            # A Subject Area someone made has no fixed reports: it is listed once, by its name
            for name in own if subject["builtin"] else ("",):
                step = REPORT_STEP.get(name, "")
                last = next(
                    (r for r, plan, of in runs if (step in plan if step else of == key)),
                    None,
                )  # fmt: skip
                direct = {t for t in subject["tables"] if t != "clean.load_issues"}
                tables, todo = set(direct), list(direct)
                while todo:
                    for t in sources.get(todo.pop(), {}).get("from", []):
                        if t not in tables:
                            tables.add(t)
                            todo.append(t)
                links = [
                    {"from": f"raw.{t.removeprefix('clean.')}", "to": t, "label": "Load the data"}
                    for t in sorted(tables) if t.startswith("clean.")
                ] + [
                    {"from": s, "to": t, "label": sources[t]["step"]}
                    for t in sorted(tables) if t in sources for s in sources[t]["from"]
                ]  # fmt: skip
                behind = {t for s in _behind(step, parents) for t in reads.get(s, set())} if step else set()  # fmt: skip
                if DOCUMENTS in behind and DOCUMENTS not in tables:
                    direct.add(DOCUMENTS)
                out.append(
                    {
                        "id": f"{key}/{name or 'own'}",
                        "title": studio.REPORT_TITLES.get(name, subject["name"]),
                        "area": area["name"],
                        "areaKey": key,
                        "subject": subject["name"],
                        "lastRun": None
                        if last is None
                        else {
                            "id": last.id,
                            "at": last.finished_at.isoformat()
                            if last.finished_at
                            else None,
                        },
                        "direct": sorted(direct),
                        "links": links,
                    }
                )
    return {"reports": out}
