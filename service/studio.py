"""The backend's side of the Studio: real data in the shapes the screens already use.

catalog   what the Studio offers: the business area, the blocks (one per pipeline step),
          and the flow on the canvas, read from usecase.yaml and the manifests
runs      test, sandbox and live runs as the Runs screen lists them
report    figures, breakdowns and the cases waiting for a person, from the latest run
"""

from __future__ import annotations

import csv
import datetime as dt
from collections.abc import Callable
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from service import catalog
from service.config import LOCKED_SETTINGS, Config
from service.models import (
    Case,
    Dataset,
    Dispute,
    Run,
    RunFinding,
    RunStep,
)
from service.readiness import app_config

PREFIX = "sg-"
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
    ("match", "refs", "rules", "agent", "final", "verify"),
    ("route",),
    ("cap", "file", "rollback", "outcomes"),
)
AREA_ID = "commercial-finance"
SUBJECT_ID = "promotion-deductions"
TITLE = "ShelfGuard: dispute unearned promotion deductions"
GOAL = (
    "Check every retailer promotion deduction against its signed agreement and the "
    "proof that the promotion ran, and dispute the ones that were not earned."
)
KPIS = ("Deducted", "Disputable", "Auto-filed", "Held")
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


def studio_catalog(db: Session, config: Config) -> dict[str, Any]:
    flow = catalog.flow(db, config)
    spec = catalog.usecase(config)
    changed = catalog.overrides(db)
    block_types: dict[str, dict[str, Any]] = {
        "trigger": {
            "kind": "trigger",
            "title": "Trigger",
            "description": "Starts a run",
            "fields": [
                {"key": "when", "label": "When it runs", "type": "select",
                 "options": list(SCHEDULES), "required": True,
                 "placeholder": "Choose a schedule"},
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
    subject_blocks = []
    for step in flow["steps"]:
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
        subject_blocks.append(
            {
                "id": type_,
                "name": step["title"],
                "type": {"ai": "ai", "check": "check"}.get(kind, "read"),
                "description": _sentence(step["description"]),
            }
        )

    nodes: list[dict[str, Any]] = [
        {"id": "trigger", "type": "trigger", "column": 0, "row": 0,
         "config": {"when": "On demand"}}
    ]  # fmt: skip
    for column, ids in enumerate(COLUMNS, start=1):
        for row, step_id in enumerate(ids):
            nodes.append(
                {"id": step_id, "type": PREFIX + step_id, "column": column, "row": row,
                 "config": dict(changed.get(step_id, {}))}
            )  # fmt: skip
    nodes.append(
        {"id": "queue", "type": QUEUE, "column": 3, "row": 1,
         "config": {"approver": APPROVER}}
    )  # fmt: skip
    placed = {n["id"] for n in nodes}
    order = [s.id for s in spec.steps if s.block and s.id in placed]
    chain = ["trigger", *order]
    edges = [{"from": a, "to": b} for a, b in zip(chain, chain[1:], strict=False)]
    edges.append({"from": "route", "to": "queue"})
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

    app = app_config(db)
    dataset = db.get(Dataset, app.active_dataset_id) if app.active_dataset_id else None
    limit = dataset.filing_limit if dataset else None
    limit_text = f"INR {limit:,.0f}" if limit is not None else "the limit in meta.json"
    tables = [
        f"raw.{name}" for name in ("deductions", "visits", "sales_weekly", "stores")
    ]
    return {
        "industry": "CPG",
        "area": {
            "id": AREA_ID,
            "name": "Commercial finance",
            "approverRole": APPROVER,
            "breakdowns": ["retailer", "reason"],
            "subject": {
                "id": SUBJECT_ID,
                "name": "Promotion deductions",
                "goldTables": tables,
                "kpis": list(KPIS),
                "blocks": subject_blocks,
            },
        },
        "blockTypes": block_types,
        "queueType": QUEUE,
        "outputs": outputs,
        "graph": graph,
        "useCase": {"title": TITLE, "goal": GOAL},
        "kpis": [{"id": k.lower().replace(" ", "_"), "title": k} for k in KPIS],
        "intake": {
            "goal": GOAL,
            "action": "Writes an evidence pack to the outbox and records the dispute in the ledger",
            "changeLimit": f"A dispute is filed automatically only up to {limit_text}, and only "
            "when the finding is invalid or partial",
            "guardrails": [
                "A valid deduction is never filed",
                "Every filing cites its agreements",
                "Unclear cases go to the analyst",
                "Nothing leaves this machine",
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


def graph_problems(config: Config, graph: dict[str, Any] | None) -> list[str]:
    """What stops the canvas standing for the pipeline: every step must be on it."""
    if not graph:
        return ["the flow is empty"]
    on = {n.get("type") for n in graph.get("nodes", []) if not n.get("off")}
    missing = [s for s in pipeline_steps(config) if PREFIX + s not in on]
    if missing:
        titles = ", ".join(catalog.STEP_INFO.get(s, ("", s))[1] for s in missing[:3])
        more = f" and {len(missing) - 3} more" if len(missing) > 3 else ""
        return [f"these steps are off or missing: {titles}{more}"]
    return []


def graph_settings(
    config: Config, graph: dict[str, Any] | None
) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """The settings typed into the properties panel, checked against each block."""
    found: dict[str, dict[str, Any]] = {}
    problems: list[str] = []
    steps = set(pipeline_steps(config))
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
        "n": number,
        "startedAt": millis(run.created_at),
        "state": run.status,
        "stepsDone": run.steps_done,
        "current": run.current_step,
        "steps": steps,
        "ms": int(run.runtime_s * 1000),
        "errors": run.errors,
    }


def test_runs(db: Session, limit: int = 10) -> list[dict[str, Any]]:
    """Newest first, numbered from the first test run ever made."""
    total = (
        db.scalar(select(func.count()).select_from(Run).where(Run.mode == "test")) or 0
    )
    runs = db.scalars(
        select(Run).where(Run.mode == "test").order_by(Run.id.desc()).limit(limit)
    )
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


def scheduled_runs(db: Session, mode: str, limit: int = 6) -> list[dict[str, Any]]:
    """Sandbox and live runs: what each one filed (or would) and held."""
    datasets = {d.id: d for d in db.scalars(select(Dataset))}
    rows = []
    for run in db.scalars(
        select(Run).where(Run.mode == mode).order_by(Run.id.desc()).limit(limit)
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


def _retailers(config: Config, dataset: Dataset) -> dict[str, str]:
    path = catalog.dataset_dir(config, dataset) / "retailers.csv"
    if not path.is_file():
        return {}
    with path.open(encoding="utf-8", newline="") as handle:
        return {r["retailer_id"]: r["name"] for r in csv.DictReader(handle)}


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


def report(db: Session, config: Config) -> dict[str, Any]:
    app = app_config(db)
    dataset = db.get(Dataset, app.active_dataset_id) if app.active_dataset_id else None
    empty: dict[str, Any] = {
        "source": None, "periods": {}, "narrative": [], "decisions": [], "waiting": 0,
    }  # fmt: skip
    if dataset is None:
        return empty
    good = select(Run).where(Run.dataset_id == dataset.id, Run.status == "ok")
    run = db.scalars(good.order_by(Run.id.desc()).limit(1)).first()
    if run is None:
        return empty
    findings = list(db.scalars(select(RunFinding).where(RunFinding.run_id == run.id)))
    retailers = _retailers(config, dataset)

    open_cases = select(Case).where(
        Case.dataset_id == dataset.id, Case.status.in_(("open", "in_review"))
    )
    waiting = db.scalar(select(func.count()).select_from(open_cases.subquery())) or 0
    decisions = []
    for case in db.scalars(
        open_cases.order_by(Case.disputable_amount.desc(), Case.amount_deducted.desc())
        .limit(20)
    ):  # fmt: skip
        finding = db.get(RunFinding, case.finding_id)
        if finding is not None:
            name = retailers.get(case.retailer_id, case.retailer_id)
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
            "mode": run.mode,
            "dataset": dataset.name,
            "at": millis(run.finished_at),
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
    }


def notices(db: Session, config: Config) -> list[dict[str, str]]:
    data = report(db, config)
    out = []
    if data["waiting"]:
        out.append(
            {"id": f"queue-{data['waiting']}", "badge": "Queue",
             "title": f"{data['waiting']} cases wait for a person",
             "text": "Open Report to decide them.", "pattern": "grid"}
        )  # fmt: skip
    run = db.scalars(select(Run).order_by(Run.id.desc()).limit(1)).first()
    if run is not None and run.status in ("ok", "failed"):
        ok = run.status == "ok"
        out.append(
            {"id": f"run-{run.id}", "badge": "Run",
             "title": f"The latest {run.mode} run {'finished' if ok else 'failed'}",
             "text": data["narrative"][0] if ok and data["narrative"] else "; ".join(run.errors)[:160],
             "pattern": "rays"}
        )  # fmt: skip
    app = app_config(db)
    if not app.owner.strip():
        out.append(
            {"id": "owner", "badge": "Spec", "title": "The use case has no owner",
             "text": "Add one before it can go live.", "pattern": "orbit"}
        )  # fmt: skip
    return out
