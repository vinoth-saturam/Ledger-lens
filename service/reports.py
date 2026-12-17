"""The client reports, from what runs and people have already recorded.

Nothing here decides a finding, an amount or a route: it counts, adds up and lays out
what the blocks produced. Every report has the same shape, so one screen shows them all:
stats, sections (columns and rows), and a detail behind a row.

Run reports (retailers, compliance, agreements, sales) read the latest good run of the
use case. The queue and the ledger belong to the data, so they read cases and disputes.

A built report is kept in memory until its inputs change (another run, a case decided, a
dispute filed): the Studio asks for the same reports on every visit, and building all of
them again each time made the Report screen slow on a remote database.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import statistics
import threading
from collections import Counter, OrderedDict, defaultdict
from collections.abc import Callable
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from service import scorecard
from service.config import Config
from service.models import (
    OPEN_CASE_STATUSES,
    Case,
    Dispute,
    Run,
    RunCompliance,
    RunFinding,
    RunSalesLift,
    RunStoreCompliance,
    User,
)
from service.studio import (
    HELD,
    REPORT_TITLES,
    _retailers,
    dataset_for_use_case,
    good_run,
    inr,
    millis,
)

Row = dict[str, Any]
ZERO = Decimal(0)
NO_RUN = "Nothing has run yet. Start a test run, then open this report."
NO_KPIS = (
    "The latest run did not keep this table. Run the use case again (a test run is "
    "enough) to fill this report."
)


def col(key: str, label: str, type_: str = "text") -> Row:
    return {"key": key, "label": label, "type": type_}


def stat(label: str, value: Any, type_: str = "int") -> Row:
    return {"label": label, "value": value, "type": type_}


def section(
    id_: str, title: str, columns: list[Row], rows: list[Row], text: str = ""
) -> Row:
    return {"id": id_, "title": title, "text": text, "columns": columns, "rows": rows}


def words(value: str) -> str:
    return value.replace("_", " ")


def money(value: Decimal) -> float:
    return float(value.quantize(Decimal("0.01")))


def pct(part: float | Decimal, whole: float | Decimal) -> float | None:
    return round(float(part) / float(whole) * 100, 1) if whole else None


class Context:
    """The active dataset and the latest good run of the use case."""

    def __init__(self, db: Session, config: Config, use_case_id: int | None) -> None:
        self.db = db
        self.use_case_id = use_case_id
        self.dataset = dataset_for_use_case(db, use_case_id)
        self.run: Run | None = None
        # False: the canvas changed since the run read here (the figures are its last ones)
        self.current = True
        self.names: dict[str, str] = {}
        if self.dataset is not None:
            self.run, self.current = good_run(db, self.dataset.id, use_case_id)
            self.names = _retailers(config, self.dataset)

    def retailer(self, retailer_id: str) -> str:
        return self.names.get(retailer_id, retailer_id)

    def findings(self) -> list[RunFinding]:
        if self.run is None:
            return []
        return list(
            self.db.scalars(
                select(RunFinding)
                .where(RunFinding.run_id == self.run.id)
                .order_by(RunFinding.deduction_id)
            )
        )

    def terms(self) -> dict[str, Row]:
        """The consolidated agreements, as consolidate_amendments returned them."""
        if self.run is None:
            return {}
        return {a["agreement_id"]: a for a in self.run.agreements}

    def cases(self) -> list[tuple[Case, RunFinding]]:
        if self.dataset is None:
            return []
        rows = self.db.execute(
            select(Case, RunFinding)
            .join(RunFinding, RunFinding.id == Case.finding_id)
            .where(Case.dataset_id == self.dataset.id)
            .order_by(Case.deduction_id)
        )
        return [(case, finding) for case, finding in rows]

    def disputes(self) -> list[tuple[Dispute, Case]]:
        if self.dataset is None:
            return []
        rows = self.db.execute(
            select(Dispute, Case)
            .join(Case, Case.id == Dispute.case_id)
            .where(Case.dataset_id == self.dataset.id)
            .order_by(Dispute.id.desc())
        )
        return [(dispute, case) for dispute, case in rows]

    def age(self, day: dt.date) -> int:
        as_of = (
            dt.date.fromisoformat(self.dataset.as_of_date)
            if self.dataset and self.dataset.as_of_date
            else dt.date.today()
        )
        return max((as_of - day).days, 0)


def _run_report(ctx: Context, **parts: Any) -> Row:
    run = ctx.run
    return {
        "source": None
        if run is None or ctx.dataset is None
        else (
            f"From {run.mode} run {run.id} on “{ctx.dataset.name}”, "
            f"as of {ctx.dataset.as_of_date}."
            + (
                ""
                if ctx.current
                else " The canvas changed since: run it again to refresh."
            )
        ),
        "stats": [],
        "sections": [],
        "note": "",
        "empty": "" if run is not None else NO_RUN,
        **parts,
    }


# --- retailers ------------------------------------------------------------------------


def retailers(ctx: Context) -> Row:
    groups: dict[str, list[RunFinding]] = defaultdict(list)
    for f in ctx.findings():
        groups[f.retailer_id].append(f)
    filed: dict[str, Decimal] = defaultdict(Decimal)
    for dispute, case in ctx.disputes():
        filed[case.retailer_id] += dispute.amount
    rows: list[Row] = []
    for retailer_id, items in groups.items():
        deducted = sum((f.amount_deducted for f in items), ZERO)
        disputable = sum((f.disputable_amount for f in items), ZERO)
        auto = [f for f in items if f.route == "auto_filed"]
        reasons = Counter(f.reason for f in items if f.reason)
        rows.append(
            {
                "_key": retailer_id,
                "retailer": ctx.retailer(retailer_id),
                "deductions": len(items),
                "deducted": money(deducted),
                "disputable": money(disputable),
                "share": pct(disputable, deducted),
                "reason": words(reasons.most_common(1)[0][0]) if reasons else "",
                "auto": len(auto),
                "autoAmount": money(sum((f.disputable_amount for f in auto), ZERO)),
                "held": sum(1 for f in items if f.route == "analyst"),
                "filed": money(filed.get(retailer_id, ZERO)),
            }
        )
    rows.sort(key=lambda r: -r["disputable"])
    every = [f for items in groups.values() for f in items]
    deducted = sum((f.amount_deducted for f in every), ZERO)
    disputable = sum((f.disputable_amount for f in every), ZERO)
    return _run_report(
        ctx,
        stats=[
            stat("Deducted", money(deducted), "money"),
            stat("Not earned", money(disputable), "money"),
            stat("Share not earned", pct(disputable, deducted), "pct"),
            stat("Retailers", len(rows)),
        ],
        sections=[
            section(
                "retailers",
                "Retailers",
                [
                    col("retailer", "Retailer"),
                    col("deductions", "Deductions", "int"),
                    col("deducted", "Deducted", "money"),
                    col("disputable", "Not earned", "money"),
                    col("share", "Share", "pct"),
                    col("reason", "Most common reason"),
                    col("auto", "Auto-file", "int"),
                    col("autoAmount", "Auto-file amount", "money"),
                    col("held", "Held", "int"),
                    col("filed", "In the ledger", "money"),
                ],
                rows,
                "Largest amount not earned first. Open a retailer to see why.",
            )
        ]
        if rows
        else [],
    )


def retailer_detail(ctx: Context, key: str) -> Row | None:
    items = sorted(
        (f for f in ctx.findings() if f.retailer_id == key and f.route != "none"),
        key=lambda f: -f.disputable_amount,
    )
    return {
        "title": f"{ctx.retailer(key)}: deductions to dispute or review",
        "columns": [
            col("deduction", "Deduction"),
            col("month", "Month"),
            col("deducted", "Deducted", "money"),
            col("disputable", "Not earned", "money"),
            col("finding", "Finding"),
            col("route", "Route"),
            col("file", "Deciding file"),
            col("how", "Calculation"),
        ],
        "rows": [
            {
                "deduction": f.deduction_id,
                "month": f.month,
                "deducted": money(f.amount_deducted),
                "disputable": money(f.disputable_amount),
                "finding": words(f.reason or f.finding),
                "route": words(f.route),
                "file": f.deciding_file,
                "how": f.calculation,
            }
            for f in items
        ],
    }  # fmt: skip


# --- the analyst queue ----------------------------------------------------------------


def _held(code: str) -> str:
    return HELD.get(code, words(code).lower() or "held for review")


def queue(ctx: Context) -> Row:
    waiting = [(c, f) for c, f in ctx.cases() if c.status in OPEN_CASE_STATUSES]
    waiting.sort(key=lambda p: (-p[0].disputable_amount, -p[0].amount_deducted))
    groups: dict[str, list[tuple[Case, RunFinding]]] = defaultdict(list)
    for case, finding in waiting:
        groups[case.exception].append((case, finding))
    why: list[Row] = [
        {
            "why": _held(code),
            "cases": len(items),
            "deducted": money(sum((c.amount_deducted for c, _ in items), ZERO)),
            "disputable": money(sum((c.disputable_amount for c, _ in items), ZERO)),
            "oldest": max(ctx.age(f.deducted_on) for _, f in items),
        }
        for code, items in sorted(groups.items(), key=lambda g: -len(g[1]))
    ]
    rows: list[Row] = [
        {
            "_key": str(c.id),
            "deduction": c.deduction_id,
            "retailer": ctx.retailer(c.retailer_id),
            "month": c.month,
            "finding": words(c.reason or c.finding),
            "why": _held(c.exception),
            "deducted": money(c.amount_deducted),
            "disputable": money(c.disputable_amount),
            "age": ctx.age(f.deducted_on),
            "status": words(c.status),
        }
        for c, f in waiting
    ]
    return {
        "source": None
        if ctx.dataset is None
        else (
            f"The cases open now on “{ctx.dataset.name}”. Age is counted from the "
            f"deduction date to {ctx.dataset.as_of_date}."
        ),
        "stats": [
            stat("Cases waiting", len(rows)),
            stat("Not earned in the queue", sum(r["disputable"] for r in rows), "money"),
            stat("Deducted in the queue", sum(r["deducted"] for r in rows), "money"),
            stat("Oldest (days)", max((r["age"] for r in rows), default=0)),
        ],
        "sections": [
            section(
                "why",
                "Why they are held",
                [
                    col("why", "Held because"),
                    col("cases", "Cases", "int"),
                    col("deducted", "Deducted", "money"),
                    col("disputable", "Not earned", "money"),
                    col("oldest", "Oldest (days)", "int"),
                ],
                why,
            ),
            section(
                "cases",
                "Cases",
                [
                    col("deduction", "Deduction"),
                    col("retailer", "Retailer"),
                    col("month", "Month"),
                    col("finding", "Finding"),
                    col("why", "Held because"),
                    col("deducted", "Deducted", "money"),
                    col("disputable", "Not earned", "money"),
                    col("age", "Age (days)", "int"),
                    col("status", "Status"),
                ],
                rows,
                "Open a case to see its evidence. The Overview offers the 20 largest to decide.",
            ),
        ]
        if rows
        else [],
        "note": "The queue is an exception route, not an approval step.",
        "empty": ""
        if rows
        else "No case is waiting. Cases are opened by a live run, not by a test run.",
    }  # fmt: skip


def queue_detail(ctx: Context, key: str) -> Row | None:
    for case, finding in ctx.cases():
        if str(case.id) == key:
            return {
                "title": f"{case.deduction_id}: evidence",
                "text": finding.calculation,
                "columns": [
                    col("source", "Source"),
                    col("id", "Id"),
                    col("quote", "Quote"),
                ],
                "rows": [
                    {
                        "source": e["source"],
                        "id": e["id"],
                        "quote": e.get("quote") or "",
                    }
                    for e in finding.evidence
                ],
            }
    return None


# --- the dispute ledger ---------------------------------------------------------------


def ledger(ctx: Context) -> Row:
    users = {u.id: u.name for u in ctx.db.scalars(select(User))}
    rows: list[Row] = [
        {
            "_key": str(d.id),
            "deduction": c.deduction_id,
            "retailer": ctx.retailer(c.retailer_id),
            "month": c.month,
            "finding": words(c.reason or c.finding),
            "amount": money(d.amount),
            "status": words(d.status),
            "filedAt": millis(d.filed_at),
            "by": users.get(d.filed_by, "a person") if d.filed_by else "automatic",
            "pack": d.pack_file,
        }
        for d, c in ctx.disputes()
    ]
    auto = sum(1 for r in rows if r["by"] == "automatic")
    return {
        "source": None
        if ctx.dataset is None
        else f"Every dispute filed on “{ctx.dataset.name}”.",
        "stats": [
            stat("Disputes filed", len(rows)),
            stat("Amount filed", sum(r["amount"] for r in rows), "money"),
            stat("Filed automatically", auto),
            stat("Filed by a person", len(rows) - auto),
        ],
        "sections": [
            section(
                "disputes",
                "Disputes",
                [
                    col("deduction", "Deduction"),
                    col("retailer", "Retailer"),
                    col("month", "Month"),
                    col("finding", "Finding"),
                    col("amount", "Amount", "money"),
                    col("status", "Status"),
                    col("filedAt", "Filed", "time"),
                    col("by", "Filed by"),
                    col("pack", "Pack in the outbox"),
                ],
                rows,
                "Newest first. Open a dispute to read its evidence pack.",
            )
        ]
        if rows
        else [],
        "note": "Retailer replies are not recorded yet, so there is no won, lost or "
        "recovered figure.",
        "empty": "" if rows else "Nothing has been filed yet. Only a live run files.",
    }  # fmt: skip


def ledger_detail(ctx: Context, key: str) -> Row | None:
    for dispute, case in ctx.disputes():
        if str(dispute.id) == key:
            return {
                "title": f"{case.deduction_id}: evidence pack",
                "text": dispute.pack_text or "The pack text was not kept.",
                "columns": [],
                "rows": [],
            }
    return None


# --- compliance -----------------------------------------------------------------------


def verdict(row: RunCompliance) -> str:
    """The wording for rules 5 and 6, with the same comparisons the rules block makes."""
    if not row.enough_visits:
        return "not enough visits"
    visited = row.stores_visited
    if visited == 0 or row.stores_complying * 100 < row.threshold_pct * visited:
        return "below threshold"
    return "met"


def compliance(ctx: Context) -> Row:
    if ctx.run is None:
        return _run_report(ctx)
    months = list(
        ctx.db.scalars(select(RunCompliance).where(RunCompliance.run_id == ctx.run.id))
    )
    if not months:
        return _run_report(ctx, empty=NO_KPIS)
    terms = ctx.terms()
    claimed: dict[tuple[str, str], list[RunFinding]] = defaultdict(list)
    for f in ctx.findings():
        for agreement_id in f.agreement_ids:
            claimed[(agreement_id, f.month)].append(f)
    order = {"below threshold": 0, "not enough visits": 1, "met": 2}
    rows: list[Row] = []
    for m in months:
        agreement = terms.get(m.agreement_id, {})
        deductions = claimed.get((m.agreement_id, m.month), [])
        rows.append(
            {
                "_key": f"{m.agreement_id}|{m.month}",
                "agreement": m.agreement_id,
                "retailer": ctx.retailer(agreement.get("retailer_id", "")),
                "mechanic": words(agreement.get("mechanic", "")),
                "month": m.month,
                "stores": m.stores_in_scope,
                "visited": m.stores_visited,
                "complying": m.stores_complying,
                "rate": pct(m.stores_complying, m.stores_visited),
                "threshold": m.threshold_pct,
                "verdict": verdict(m),
                "deductions": len(deductions),
                "deducted": money(sum((f.amount_deducted for f in deductions), ZERO)),
            }
        )
    rows.sort(
        key=lambda r: (order[r["verdict"]], -r["deducted"], r["agreement"], r["month"])
    )
    mechanics: dict[str, list[Row]] = defaultdict(list)
    for r in rows:
        mechanics[r["mechanic"]].append(r)
    by_mechanic: list[Row] = [
        {
            "mechanic": name,
            "months": len(items),
            "met": sum(1 for r in items if r["verdict"] == "met"),
            "below": sum(1 for r in items if r["verdict"] == "below threshold"),
            "thin": sum(1 for r in items if r["verdict"] == "not enough visits"),
            "rate": pct(
                sum(r["complying"] for r in items), sum(r["visited"] for r in items)
            ),
        }
        for name, items in sorted(mechanics.items())
    ]
    return _run_report(
        ctx,
        stats=[
            stat("Agreement months", len(rows)),
            stat("Below threshold", sum(m["below"] for m in by_mechanic)),
            stat("Not enough visits", sum(m["thin"] for m in by_mechanic)),
            stat(
                "Store compliance",
                pct(sum(r["complying"] for r in rows), sum(r["visited"] for r in rows)),
                "pct",
            ),
        ],
        sections=[
            section(
                "mechanics",
                "By mechanic",
                [
                    col("mechanic", "Mechanic"),
                    col("months", "Agreement months", "int"),
                    col("met", "Met", "int"),
                    col("below", "Below threshold", "int"),
                    col("thin", "Not enough visits", "int"),
                    col("rate", "Visited stores complying", "pct"),
                ],
                by_mechanic,
            ),
            section(
                "months",
                "Agreement months",
                [
                    col("agreement", "Agreement"),
                    col("retailer", "Retailer"),
                    col("mechanic", "Mechanic"),
                    col("month", "Month"),
                    col("stores", "Stores", "int"),
                    col("visited", "Visited", "int"),
                    col("complying", "Complying", "int"),
                    col("rate", "Compliance", "pct"),
                    col("threshold", "Threshold", "pct"),
                    col("verdict", "Result"),
                    col("deductions", "Deductions", "int"),
                    col("deducted", "Deducted", "money"),
                ],
                rows,
                "Failures first. Open a row to see each store and its visits.",
            ),
        ],
        note="Measured by compute_compliance_kpis from visits and rep notes. A finding "
        "also depends on the earlier rules, and on any correction the agent proposed.",
    )


def compliance_detail(ctx: Context, key: str) -> Row | None:
    agreement_id, _, month = key.partition("|")
    if ctx.run is None:
        return None
    stores = ctx.db.scalars(
        select(RunStoreCompliance)
        .where(
            RunStoreCompliance.run_id == ctx.run.id,
            RunStoreCompliance.agreement_id == agreement_id,
            RunStoreCompliance.month == month,
        )
        .order_by(RunStoreCompliance.complies, RunStoreCompliance.store_id)
    )
    return {
        "title": f"{agreement_id}, {month}: each store",
        "columns": [
            col("store", "Store"),
            col("result", "Result"),
            col("visits", "Visits", "int"),
            col("shown", "Showed the mechanic", "int"),
            col("oos", "Out of stock", "int"),
            col("ids", "Visit ids"),
            col("note", "Rep note that overrode a tick"),
        ],
        "rows": [
            {
                "store": s.store_id,
                "result": "not visited"
                if not s.visits
                else "complies"
                if s.complies
                else "does not comply",
                "visits": s.visits,
                "shown": s.mechanic_shown,
                "oos": s.out_of_stock,
                "ids": s.visit_ids.replace("|", ", "),
                "note": f"{s.override_visit_ids.replace('|', ', ')}: “{s.note_quote}”"
                if s.override_visit_ids
                else "",
            }
            for s in stores
        ],
    }


# --- agreements -----------------------------------------------------------------------

TERMS = (
    ("retailer_id", "Retailer"),
    ("mechanic", "Mechanic"),
    ("promo_code", "Promo code"),
    ("start", "Start"),
    ("end", "End"),
    ("stores", "Stores"),
    ("cluster", "Cluster"),
    ("products", "Products"),
    ("monthly_fee", "Monthly fee"),
    ("threshold_pct", "Compliance threshold %"),
    ("shelf_share_pct", "Shelf share %"),
)


def _changed(agreement: Row) -> list[str]:
    """The terms whose value in force came from an amendment."""
    sources = agreement.get("source_file", {})
    return [label for key, label in TERMS if "_amend_" in sources.get(key, "")]


def agreements(ctx: Context) -> Row:
    terms = ctx.terms()
    if ctx.run is not None and not terms:
        return _run_report(ctx, empty=NO_KPIS)
    rows: list[Row] = [
        {
            "_key": ident,
            "agreement": ident,
            "retailer": ctx.retailer(a["retailer_id"]),
            "mechanic": words(a["mechanic"]),
            "code": a["promo_code"],
            "start": a["start"],
            "end": a["end"],
            "stores": len(a["stores"]),
            "fee": a["monthly_fee"],
            "threshold": a["threshold_pct"],
            "share": a.get("shelf_share_pct"),
            "amendments": len(a.get("amendments", [])),
            "changed": ", ".join(_changed(a)),
        }
        for ident, a in sorted(terms.items())
    ]
    return _run_report(
        ctx,
        stats=[
            stat("Agreements", len(rows)),
            stat("Amended", sum(1 for r in rows if r["amendments"])),
            stat("Amendment files", sum(r["amendments"] for r in rows)),
            stat(
                "Need review", sum(1 for a in terms.values() if a.get("needs_review"))
            ),
        ],
        sections=[
            section(
                "agreements",
                "Terms in force",
                [
                    col("agreement", "Agreement"),
                    col("retailer", "Retailer"),
                    col("mechanic", "Mechanic"),
                    col("code", "Promo code"),
                    col("start", "Start"),
                    col("end", "End"),
                    col("stores", "Stores", "int"),
                    col("fee", "Monthly fee", "money"),
                    col("threshold", "Threshold", "pct"),
                    col("share", "Shelf share", "pct"),
                    col("amendments", "Amendments", "int"),
                    col("changed", "Changed by an amendment"),
                ],
                rows,
                "Open an agreement to see which file set each term, with the line.",
            )
        ]
        if rows
        else [],
        note="The highest-numbered amendment that states a term wins, for every period.",
    )


def agreement_detail(ctx: Context, key: str) -> Row | None:
    a = ctx.terms().get(key)
    if a is None:
        return None
    sources, quotes = a.get("source_file", {}), a.get("quotes", {})
    rows: list[Row] = []
    for name, label in TERMS:
        value = a.get(name)
        if value in (None, "", []):
            continue
        if name == "retailer_id":
            value = f"{ctx.retailer(str(value))} ({value})"
        elif name == "mechanic":
            value = words(str(value))
        elif name == "monthly_fee":
            value = inr(float(value))
        elif name in ("threshold_pct", "shelf_share_pct"):
            value = f"{value:g}%"
        elif isinstance(value, list):
            value = ", ".join(str(v) for v in value)
        rows.append(
            {
                "term": label,
                "value": str(value),
                # a cluster's stores come from the file that named the cluster
                "file": sources.get(name)
                or (sources.get("cluster", "") if name == "stores" else ""),
                "quote": quotes.get(name) or "",
            }
        )
    return {
        "title": f"{key}: terms and where they come from",
        "columns": [
            col("term", "Term"),
            col("value", "In force"),
            col("file", "Set by"),
            col("quote", "The line in that file"),
        ],
        "rows": rows,
    }


# --- sales ----------------------------------------------------------------------------


def sales(ctx: Context) -> Row:
    if ctx.run is None:
        return _run_report(ctx)
    weeks: dict[str, list[RunSalesLift]] = defaultdict(list)
    for item in ctx.db.scalars(
        select(RunSalesLift).where(RunSalesLift.run_id == ctx.run.id)
    ):
        weeks[item.agreement_id].append(item)
    if not weeks:
        return _run_report(ctx, empty=NO_KPIS)
    terms = ctx.terms()
    rows: list[Row] = []
    for ident, items in sorted(weeks.items()):
        agreement = terms.get(ident, {})
        average = sum(w.units for w in items) / len(items)
        baseline = items[0].baseline_units
        rows.append(
            {
                "_key": ident,
                "agreement": ident,
                "retailer": ctx.retailer(agreement.get("retailer_id", "")),
                "mechanic": words(agreement.get("mechanic", "")),
                "weeks": len(items),
                "units": round(average, 1),
                "baseline": None if baseline is None else round(baseline, 1),
                "lift": None if not baseline else pct(average - baseline, baseline),
            }
        )
    rows.sort(key=lambda r: (r["lift"] is None, -(r["lift"] or 0.0)))
    lifts = [r["lift"] for r in rows if r["lift"] is not None]
    return _run_report(
        ctx,
        stats=[
            stat("Agreements with sales", len(rows)),
            stat("With a baseline", len(lifts)),
            stat(
                "Median lift",
                round(statistics.median(lifts), 1) if lifts else None,
                "pct",
            ),
            stat("Sales rose", sum(1 for v in lifts if v > 0)),
        ],
        sections=[
            section(
                "lift",
                "Sales while each promotion ran",
                [
                    col("agreement", "Agreement"),
                    col("retailer", "Retailer"),
                    col("mechanic", "Mechanic"),
                    col("weeks", "Weeks", "int"),
                    col("units", "Units a week", "number"),
                    col("baseline", "Before it started", "number"),
                    col("lift", "Lift", "pct"),
                ],
                rows,
                "Highest lift first. A blank means there are no sales weeks before the "
                "promotion to compare with.",
            )
        ],
        note="Supporting evidence only: sales never decide a finding.",
    )


def sales_detail(ctx: Context, key: str) -> Row | None:
    if ctx.run is None:
        return None
    items = ctx.db.scalars(
        select(RunSalesLift)
        .where(RunSalesLift.run_id == ctx.run.id, RunSalesLift.agreement_id == key)
        .order_by(RunSalesLift.week)
    )
    return {
        "title": f"{key}: week by week",
        "columns": [
            col("week", "Week"),
            col("units", "Units", "int"),
            col("lift", "Against the baseline", "pct"),
        ],
        "rows": [
            {
                "week": w.week.isoformat(),
                "units": w.units,
                "lift": None if w.lift_pct is None else round(w.lift_pct, 1),
            }
            for w in items
        ],
    }


# --- the recovery forecast ------------------------------------------------------------

LIKELY = {
    "duplicate": "Duplicate deduction",
    "outside_dates": "Outside the agreement dates",
    "wrong_stores": "Stores not in the agreement",
    "below_compliance": "Below the compliance threshold",
    "over_fee": "More than the monthly fee",
    "no_agreement": "No agreement found",
    "nothing_to_recover": "Nothing to recover",
}
NO_FORECAST = (
    "The latest run did not include the recovery forecast step. Run the Recovery forecast "
    "canvas (a test run is enough) to fill this report."
)


def forecast(ctx: Context) -> Row:
    if ctx.run is not None and "forecast" not in (ctx.run.progress or {}).get(
        "plan", []
    ):
        return _run_report(ctx, empty=NO_FORECAST)
    held = list(ctx.run.forecast or []) if ctx.run else []
    held.sort(key=lambda fc: -float(fc["expected_amount"]))
    by_reason: dict[str, list[Row]] = defaultdict(list)
    for fc in held:
        by_reason[fc["likely_reason"]].append(fc)
    reasons: list[Row] = [
        {
            "reason": LIKELY.get(code, words(code)),
            "cases": len(items),
            "likely": sum(i["likely_amount"] for i in items),
            "expected": sum(i["expected_amount"] for i in items),
        }
        for code, items in sorted(
            by_reason.items(), key=lambda g: -sum(i["expected_amount"] for i in g[1])
        )
    ]
    sure: dict[str, float] = defaultdict(float)
    for fc in held:
        sure[fc["confidence"]] += float(fc["expected_amount"])
    rows: list[Row] = [
        {
            "_key": fc["deduction_id"],
            "deduction": fc["deduction_id"],
            "retailer": ctx.retailer(fc["retailer_id"]),
            "month": fc["month"],
            "why_held": _held(fc["exception"] or ""),
            "likely_reason": LIKELY.get(
                fc["likely_reason"], words(fc["likely_reason"])
            ),
            "expected": fc["expected_amount"],
            "range": (
                inr(fc["range_high"])
                if fc["range_low"] == fc["range_high"]
                else f"{inr(fc['range_low'])} to {inr(fc['range_high'])}"
            ),
            "high": fc["range_high"],
            "confidence": fc["confidence"].capitalize(),
            "explanation": fc["why"],
        }
        for fc in held
    ]
    return _run_report(
        ctx,
        stats=[
            stat("Held cases", len(rows)),
            stat("Expected recovery", sum(r["expected"] for r in rows), "money"),
            stat("Highest possible", sum(r["high"] for r in rows), "money"),
            stat("High confidence", round(sure["high"], 2), "money"),
        ],
        sections=[
            section(
                "reasons",
                "Where the money is likely to come from",
                [
                    col("reason", "Likely reason"),
                    col("cases", "Cases", "int"),
                    col("likely", "Found by the rules", "money"),
                    col("expected", "Expected", "money"),
                ],
                reasons,
            ),
            section(
                "cases",
                "Held cases, largest expected recovery first",
                [
                    col("deduction", "Deduction"),
                    col("retailer", "Retailer"),
                    col("month", "Month"),
                    col("why_held", "Held because"),
                    col("likely_reason", "Likely reason"),
                    col("expected", "Expected", "money"),
                    col("range", "Range"),
                    col("confidence", "Confidence"),
                    col("explanation", "Why"),
                ],
                rows,
                "Expected is the high end of the range, weighted by how sure the rules are. "
                "Open a case for its evidence and next step. The weights are assumptions until "
                "they are set from dispute outcomes.",
            ),
        ]
        if rows
        else [],
        note="A forecast, not a finding: a person decides every one of these cases.",
        empty=""
        if rows
        else NO_RUN
        if ctx.run is None
        else "The latest forecast found no held cases.",
    )


def forecast_detail(ctx: Context, key: str) -> Row | None:
    if ctx.run is not None and "forecast" not in (ctx.run.progress or {}).get(
        "plan", []
    ):
        return None
    for fc in ctx.run.forecast if ctx.run else []:
        if fc["deduction_id"] == key:
            return {
                "title": f"{key}: evidence behind the forecast",
                "text": f"{fc['why']} Next step: {fc['next_step']}",
                "columns": [
                    col("source", "Source"),
                    col("id", "Id"),
                    col("quote", "Quote"),
                ],
                "rows": [
                    {
                        "source": e["source"],
                        "id": e["id"],
                        "quote": e.get("quote") or "",
                    }
                    for e in fc.get("evidence", [])
                ],
            }
    return None


# --- promotion ROI --------------------------------------------------------------------

ACTIONS = {
    "extend": (
        "Extend",
        "Paid back well, ran in most stores, measured with confidence: propose extending it.",
    ),
    "fix_execution": (
        "Fix execution",
        "Too few stores ran it; the ones that did sold more. Raise it with the retailer "
        "(and check the deductions) before paying for more months.",
    ),
    "renegotiate": (
        "Renegotiate",
        "The extra margin did not cover the fee: lower the fee or change the mechanic.",
    ),
    "keep": ("Keep", "Paid back, or too close to call: keep watching."),
    "not_enough_data": (
        "Not enough data",
        "Too few weeks without a promotion to compare with.",
    ),
}
NO_ROI = (
    "The latest run did not include the promotion ROI step. Run the Promotion ROI "
    "canvas (a test run is enough) to fill this report."
)


def _roi_rows(ctx: Context) -> list[Row] | None:
    """The run's estimates, or None when the run did not take the ROI step."""
    if ctx.run is None:
        return []
    if "roi" not in (ctx.run.progress or {}).get("plan", []):
        return None
    return list(ctx.run.roi or [])


def roi(ctx: Context) -> Row:
    found = _roi_rows(ctx)
    if found is None:
        return _run_report(ctx, empty=NO_ROI)
    rank = {code: i for i, code in enumerate(ACTIONS)}
    found.sort(
        key=lambda e: (
            rank.get(e["recommendation"], len(rank)),
            -abs(e["incremental_margin"] - e["fee_paid"]),
            e["agreement_id"],
        )
    )
    measured = [e for e in found if e["recommendation"] != "not_enough_data"]
    fees = sum((Decimal(str(e["fee_paid"])) for e in measured), ZERO)
    margin = sum((Decimal(str(e["incremental_margin"])) for e in measured), ZERO)
    groups: list[Row] = []
    for code, (label, meaning) in ACTIONS.items():
        items = [e for e in found if e["recommendation"] == code]
        if items:
            groups.append(
                {
                    "action": label,
                    "agreements": len(items),
                    "fees": sum(e["fee_paid"] for e in items),
                    "incremental": sum(e["incremental_revenue"] for e in items),
                    "missed": sum(e["missed_revenue"] for e in items),
                    "meaning": meaning,
                }
            )
    rows: list[Row] = [
        {
            "_key": e["agreement_id"],
            "agreement": e["agreement_id"],
            "retailer": ctx.retailer(e["retailer_id"]),
            "mechanic": words(e["mechanic"]),
            "months": e["months"],
            "fees": e["fee_paid"],
            "incremental": e["incremental_revenue"],
            "lift": e["lift_pct"],
            "roi": e["roi_pct"],
            "confidence": e["confidence"].capitalize(),
            "compliance": e["compliance_pct"],
            "missed": e["missed_revenue"],
            "action": ACTIONS.get(e["recommendation"], (words(e["recommendation"]),))[
                0
            ],
            "why": e["why"],
        }
        for e in found
    ]
    used = (ctx.run.settings_used or {}) if ctx.run else {}
    gross = used.get("roi", {}).get("gross_margin_pct", 100.0)
    return _run_report(
        ctx,
        stats=[
            stat("Agreements measured", len(measured)),
            stat("Fees paid", money(fees), "money"),
            stat(
                "Incremental revenue",
                round(sum(e["incremental_revenue"] for e in measured), 2),
                "money",
            ),
            stat("Return on fees", pct(margin - fees, fees), "pct"),
            stat(
                "Missed by poor execution",
                round(sum(e["missed_revenue"] for e in found), 2),
                "money",
            ),
        ],
        sections=[
            section(
                "actions",
                "What to do",
                [
                    col("action", "Action"),
                    col("agreements", "Agreements", "int"),
                    col("fees", "Fees paid", "money"),
                    col("incremental", "Incremental revenue", "money"),
                    col("missed", "Missed revenue", "money"),
                    col("meaning", "Why"),
                ],
                groups,
            ),
            section(
                "agreements",
                "Every agreement, by action and money at stake",
                [
                    col("agreement", "Agreement"),
                    col("retailer", "Retailer"),
                    col("mechanic", "Mechanic"),
                    col("months", "Months", "int"),
                    col("fees", "Fees paid", "money"),
                    col("incremental", "Incremental revenue", "money"),
                    col("lift", "Lift", "pct"),
                    col("roi", "Return on fee", "pct"),
                    col("confidence", "Confidence"),
                    col("compliance", "Stores that ran it", "pct"),
                    col("missed", "Missed revenue", "money"),
                    col("action", "Action"),
                    col("why", "Why"),
                ],
                rows,
                "Incremental revenue is what the promoted store-product pairs sold above "
                "their own weeks with no promotion, adjusted for the market. Return on fee "
                f"is at a gross margin of {gross:g}% "
                "(100% is revenue terms). Open an agreement for its calculation and evidence.",
            ),
        ]
        if rows
        else [],
        note="An estimate to plan with, not a finding: it never changes a deduction, an "
        "amount or a filing.",
        empty=""
        if rows
        else NO_RUN
        if ctx.run is None
        else "No agreements to measure.",
    )


def roi_detail(ctx: Context, key: str) -> Row | None:
    for e in _roi_rows(ctx) or []:
        if e["agreement_id"] != key:
            continue
        fee = Decimal(str(e["fee_paid"]))
        gain = Decimal(str(e["incremental_margin"]))
        calc = (
            f"Revenue {inr(e['revenue'])} - baseline {inr(e['baseline_revenue'])} = "
            f"incremental {inr(e['incremental_revenue'])} over {e['weeks_measured']} "
            f"store-product weeks; at the gross margin, {inr(gain)} against fees of "
            f"{inr(fee)} for {e['months']} month(s)."
        )
        return {
            "title": f"{key}: {ACTIONS.get(e['recommendation'], (words(e['recommendation']),))[0]}",
            "text": f"{e['why']} {calc} "
            f"{e['coverage_pct']:g}% of its store-product pairs have a baseline.",
            "columns": [
                col("source", "Source"),
                col("id", "Id"),
                col("quote", "Quote"),
            ],
            "rows": [
                {"source": x["source"], "id": x["id"], "quote": x.get("quote") or ""}
                for x in e.get("evidence", [])
            ],
        }
    return None


# --- promotion reorder ----------------------------------------------------------------

NO_REORDER = (
    "The latest run did not include the promotion reorder step. Run the Promotion reorder "
    "canvas (a test run is enough) to fill this report."
)


def _reorder_rows(ctx: Context) -> list[Row] | None:
    """The run's reorder proposals, or None when the run did not take the reorder step."""
    if ctx.run is None:
        return []
    if "reorder" not in (ctx.run.progress or {}).get("plan", []):
        return None
    return list(ctx.run.reorder or [])


def reorder(ctx: Context) -> Row:
    found = _reorder_rows(ctx)
    if found is None:
        return _run_report(ctx, empty=NO_REORDER)
    found.sort(key=lambda p: (not p["urgent_stores"], -p["value"], p["agreement_id"]))
    rows: list[Row] = [
        {
            "_key": p["agreement_id"],
            "agreement": p["agreement_id"],
            "retailer": ctx.retailer(p["retailer_id"]),
            "mechanic": words(p["mechanic"]),
            "stores": p["stores"],
            "weekly": p["weekly_units"],
            "cover": p["cover_weeks"],
            "units": p["reorder_units"],
            "value": p["value"],
            "urgent": ", ".join(p["urgent_stores"]),
            "why": p["why"],
        }
        for p in found
    ]
    return _run_report(
        ctx,
        stats=[
            stat("Promotions to reorder for", len(found)),
            stat("Units, promotions added up", sum(p["reorder_units"] for p in found)),
            stat(
                "Value, promotions added up",
                round(sum(p["value"] for p in found), 2),
                "money",
            ),
            stat(
                "With a store out of stock", sum(1 for p in found if p["urgent_stores"])
            ),
        ],
        sections=[
            section(
                "proposals",
                "Every promotion proposed for extension, urgent first",
                [
                    col("agreement", "Agreement"),
                    col("retailer", "Retailer"),
                    col("mechanic", "Mechanic"),
                    col("stores", "Stores", "int"),
                    col("weekly", "Units a week"),
                    col("cover", "Weeks covered"),
                    col("units", "Units to order", "int"),
                    col("value", "Value", "money"),
                    col("urgent", "Out of stock recently"),
                    col("why", "Why"),
                ],
                rows,
                "Units a week are the last promoted weeks of each store-product pair. The "
                "order covers the extension plus the supplier lead time, with a safety margin, "
                "in whole cases. Open an agreement for the products in the order.",
            )
        ]
        if rows
        else [],
        note="A quantity to plan with, not a finding: it never changes a deduction, an "
        "amount or a filing. There is no stock-on-hand data, so it is not a top-up. "
        "Promotions that share stores and products overlap, so the totals above are an "
        "upper bound: order from each promotion's own row.",
        empty=""
        if rows
        else NO_RUN
        if ctx.run is None
        else "No promotion was proposed for extension in this run.",
    )


def reorder_detail(ctx: Context, key: str) -> Row | None:
    for p in _reorder_rows(ctx) or []:
        if p["agreement_id"] != key:
            continue
        return {
            "title": f"{key}: reorder {p['reorder_units']:,} units",
            "text": p["why"],
            "columns": [
                col("product", "Product"),
                col("weekly", "Units a week"),
                col("units", "Units to order", "int"),
                col("price", "Unit price", "money"),
                col("value", "Value", "money"),
            ],
            "rows": [
                {
                    "product": x["product_id"],
                    "weekly": x["weekly_units"],
                    "units": x["reorder_units"],
                    "price": x["unit_price"],
                    "value": x["value"],
                }
                for x in p["lines"]
            ],
        }
    return None


# --- promotion pass-through -----------------------------------------------------------

NO_PASS_THROUGH = (
    "The latest run did not include the promotion pass-through step. Run the Promotion "
    "pass-through canvas (a test run is enough) to fill this report."
)
TERMS_TO_ASK = {
    "pay_per_unit": (
        "Pay per unit sold",
        "The fee was worth more than the discount even while the price was live: pay for each "
        "unit sold at the promotional price, up to today's fee.",
    ),
    "pay_for_live_weeks": (
        "Pay for the live weeks",
        "The discount was fair while it ran, but too many weeks were at full price: pay only "
        "for the weeks the price was live.",
    ),
    "invest": (
        "Invest here",
        "Shoppers got clearly more than the brand paid for: a partner to move promotion money to.",
    ),
    "keep": ("Keep", "The fee was passed on to shoppers."),
    "not_enough_data": (
        "Not enough data",
        "The regular price is not known, or nothing was sold while it ran.",
    ),
}


def _pass_through_rows(ctx: Context) -> list[Row] | None:
    """The run's estimates, or None when the run did not take the pass-through step."""
    if ctx.run is None:
        return []
    if "passthrough" not in (ctx.run.progress or {}).get("plan", []):
        return None
    return list(ctx.run.pass_through or [])


def _added(rows: list[Row], key: str) -> Decimal:
    return sum((Decimal(str(r[key])) for r in rows), ZERO)


def passthrough(ctx: Context) -> Row:
    found = _pass_through_rows(ctx)
    if found is None:
        return _run_report(ctx, empty=NO_PASS_THROUGH)
    found.sort(key=lambda e: (-e["not_passed_on_amount"], e["agreement_id"]))
    known = [e for e in found if e["suggestion"] != "not_enough_data"]
    fees = _added(known, "fee_paid")
    gap = _added(known, "not_passed_on_amount")
    beyond = _added(known, "gap_beyond_disputes_amount")

    by_retailer: dict[str, list[Row]] = defaultdict(list)
    for e in known:
        by_retailer[e["retailer_id"]].append(e)
    retailer_rows: list[Row] = []
    for ident, some in by_retailer.items():
        paid, short = _added(some, "fee_paid"), _added(some, "not_passed_on_amount")
        retailer_rows.append(
            {
                "retailer": ctx.retailer(ident),
                "agreements": len(some),
                "fees": money(paid),
                "reached": pct(paid - short, paid),
                "gap": money(short),
                "beyond": money(_added(some, "gap_beyond_disputes_amount")),
                "short": sum(1 for e in some if e["not_passed_on_amount"] > 0),
            }
        )
    retailer_rows.sort(key=lambda r: (-r["gap"], r["retailer"]))
    terms: list[Row] = []
    for code, (label, meaning) in TERMS_TO_ASK.items():
        some = [e for e in found if e["suggestion"] == code]
        if some:
            terms.append(
                {
                    "action": label,
                    "agreements": len(some),
                    "fees": money(_added(some, "fee_paid")),
                    "per_unit": money(_added(some, "fee_if_paid_per_unit")),
                    "saving": money(
                        _added(some, "fee_paid") - _added(some, "fee_if_paid_per_unit")
                    ),
                    "meaning": meaning,
                }
            )
    rows: list[Row] = [
        {
            "_key": e["agreement_id"],
            "agreement": e["agreement_id"],
            "retailer": ctx.retailer(e["retailer_id"]),
            "months": e["months"],
            "fees": e["fee_paid"],
            "discount": e["discount_amount"],
            "through": e["pass_through_pct"],
            "gap": e["not_passed_on_amount"],
            "beyond": e["gap_beyond_disputes_amount"],
            "live": e["live_weeks_pct"],
            "paid_unit": e["fee_per_promo_unit"],
            "got_unit": e["discount_per_promo_unit_amount"],
            "action": TERMS_TO_ASK.get(e["suggestion"], (words(e["suggestion"]),))[0],
            "why": e["why"],
        }
        for e in found
    ]
    return _run_report(
        ctx,
        stats=[
            stat("Paid for price cuts", money(fees), "money"),
            stat("Reached shoppers", pct(fees - gap, fees), "pct"),
            stat("Not passed on", money(gap), "money"),
            stat("Of that, beyond any dispute", money(beyond), "money"),
            stat(
                "Agreements that fell short",
                sum(1 for e in known if e["not_passed_on_amount"] > 0),
            ),
        ],
        split={
            "title": "Where each ₹100 paid for price cuts went",
            "parts": [
                {
                    "label": "Reached shoppers as a lower price",
                    "value": money(fees - gap),
                    "pct": pct(fees - gap, fees),
                    "tone": "good",
                },
                {
                    "label": "Not passed on, in months a dispute can claim",
                    "value": money(gap - beyond),
                    "pct": pct(gap - beyond, fees),
                    "tone": "warn",
                },
                {
                    "label": "Not passed on, only the next contract can fix",
                    "value": money(beyond),
                    "pct": pct(beyond, fees),
                    "tone": "bad",
                },
            ],
        }
        if fees
        else None,
        sections=[
            section(
                "terms",
                "What to ask for in the next contract",
                [
                    col("action", "Ask"),
                    col("agreements", "Agreements", "int"),
                    col("fees", "Fees paid", "money"),
                    col("per_unit", "If paid per unit sold", "money"),
                    col("saving", "Difference", "money"),
                    col("meaning", "Why"),
                ],
                terms,
                "If paid per unit sold: the brand pays for the discount shoppers really got, "
                "never more than the fee it paid.",
            ),
            section(
                "retailers",
                "Retailers, by money not passed on",
                [
                    col("retailer", "Retailer"),
                    col("agreements", "Agreements", "int"),
                    col("short", "Fell short", "int"),
                    col("fees", "Fees paid", "money"),
                    col("reached", "Reached shoppers", "pct"),
                    col("gap", "Not passed on", "money"),
                    col("beyond", "Beyond any dispute", "money"),
                ],
                retailer_rows,
                "Each agreement counts up to its own fee, so a generous one does not hide "
                "another that fell short.",
            ),
            section(
                "agreements",
                "Every price-cut agreement",
                [
                    col("agreement", "Agreement"),
                    col("retailer", "Retailer"),
                    col("months", "Months", "int"),
                    col("fees", "Fees paid", "money"),
                    col("discount", "Discount shoppers got", "money"),
                    col("through", "Passed through", "pct"),
                    col("gap", "Not passed on", "money"),
                    col("beyond", "Beyond any dispute", "money"),
                    col("live", "Weeks the price was live", "pct"),
                    col("paid_unit", "Paid per unit", "money"),
                    col("got_unit", "Shopper got per unit", "money"),
                    col("action", "Ask"),
                ],
                rows,
                "The discount is units sold times the drop below the store's own regular "
                "price. Above 100% the retailer gave more than the brand paid. Open an "
                "agreement for the reason and its stores.",
            ),
        ]
        if rows
        else [],
        note="An estimate to negotiate with, not a finding: it never changes a deduction, an "
        "amount or a filing. What the retailer pays for the goods is not in the data, so this "
        "is not its profit. The brand can change what it pays for, not set the shelf price: "
        "have legal check the wording.",
        empty=""
        if rows
        else NO_RUN
        if ctx.run is None
        else "No agreement in this run pays for a price cut.",
    )


def passthrough_detail(ctx: Context, key: str) -> Row | None:
    for e in _pass_through_rows(ctx) or []:
        if e["agreement_id"] != key:
            continue
        files = ", ".join(x["id"] for x in e["evidence"])
        return {
            "title": f"{key}: {TERMS_TO_ASK.get(e['suggestion'], (words(e['suggestion']),))[0]}",
            "text": f"{e['why']} Paid per unit sold, the fee would have been "
            f"{inr(e['fee_if_paid_per_unit'])}. {e['disputable_months']} of {e['months']} "
            f"month(s) fell below the compliance threshold. Terms from {files}. The stores "
            "that gave the least discount come first.",
            "columns": [
                col("store", "Store"),
                col("live", "Weeks the price was live", "pct"),
                col("units", "Units at the promotional price", "int"),
                col("discount", "Discount shoppers got", "money"),
            ],
            "rows": [
                {
                    "store": x["store_id"],
                    "live": x["live_weeks_pct"],
                    "units": x["promo_units"],
                    "discount": x["discount_amount"],
                }
                for x in e["stores"]
            ],
        }
    return None


# --- revenue opportunities ------------------------------------------------------------

NO_OPPORTUNITIES = (
    "The latest run did not include the Revenue opportunities steps. Run the Revenue "
    "opportunities canvas (a test run is enough) to fill this report."
)
# What each kind of row is worth, in words: the amounts are of different kinds and are never added up
KINDS = {
    "recover": "Recover (expected)",
    "gain": "Earn more (per month)",
    "save": "Stop losing (per month)",
    "risk": "At risk",
}


def _found(ctx: Context) -> dict[str, Any]:
    return dict(ctx.run.opportunities or {}) if ctx.run else {}


def opportunities(ctx: Context) -> Row:
    run = ctx.run
    if run is not None and "opportunities" not in set(
        (run.progress or {}).get("plan", [])
    ):
        return _run_report(ctx, empty=NO_OPPORTUNITIES)
    found = _found(ctx)
    ranked: list[Row] = found.get("ranked", [])
    scores = found.get("scores") or {}
    totals = found.get("totals") or {}
    shown: list[Row] = [
        {
            "_key": r["key"],
            "kind": KINDS[r["kind"]],
            "action": r["action"],
            "worth": r["worth"],
            "sure": r["how_sure"],
            "source": r["source"],
            "why": r["why"],
        }
        for r in ranked
    ]
    folio = found.get("portfolio") or {}
    stat_rows = [
        stat("Cash to claim (expected)", folio.get("expected_held", 0.0), "money"),
        stat("Promotion fees paid", folio.get("promo_fees_paid", 0.0), "money"),
        stat("Return on promotion fees", folio.get("promo_return_pct"), "pct"),
        stat(
            "Fees that did not pay back",
            folio.get("fees_below_breakeven", 0.0),
            "money",
        ),
        stat("Upside from winners (per month)", totals.get("gain", 0.0), "money"),
        stat(
            "Revenue missed by poor execution",
            folio.get("missed_revenue", 0.0),
            "money",
        ),
    ]
    themes: list[Row] = [
        {
            "theme": x["theme"],
            "kind": KINDS[x["kind"]],
            "count": x["count"],
            "worth": x["worth"],
            "note": x["note"],
        }
        for x in found.get("themes", [])
    ]
    rates: list[Row] = [
        {
            "reason": words(x["reason"]),
            "won": x["won"],
            "lost": x["lost"],
            "start": round(x["prior_rate"] * 100, 1),
            "rate": round(x["win_rate"] * 100, 1),
            "basis": {"reason": "Learned", "prior": "Starting rate"}.get(
                x["basis"], x["basis"]
            ),
        }
        for x in scores.get("rates", [])
    ]
    cal = scores.get("calibration")
    if cal:
        learned_text = (
            f"Learned from {scores.get('outcomes_used', 0)} settled disputes. Backtest: "
            f"predicting each settled dispute from the others, the learned rates' error was "
            f"{cal['brier_learned']} against {cal['brier_starting']} for the starting rate, so "
            + (
                "they are used."
                if cal["used"]
                else "the starting rate is kept: learning did not beat it."
            )
        )
    elif scores.get("learned"):
        learned_text = (
            f"Learned from {scores.get('outcomes_used', 0)} settled disputes (too few to "
            "backtest against the starting rate yet)."
        )
    else:
        learned_text = (
            "No disputes have been settled yet, so every case uses the starting rate set in "
            "the block's settings. Record won and lost disputes in the Dispute ledger and "
            "this learns from them."
        )
    headline = found.get("headline", "")
    by = (
        "Written by a model from the figures below, each checked"
        if (found.get("headline_by") == "model")
        else "Built from the figures below"
    )
    sections = (
        [
            section(
                "themes",
                "Where the money is",
                [
                    col("theme", "What"),
                    col("count", "How many", "int"),
                    col("worth", "Worth", "money"),
                    col("kind", "Kind of amount"),
                    col("note", "What it means"),
                ],
                themes,
                f"{headline} ({by}.) Across the whole run, not only the rows below: "
                f"{int(folio.get('open_disputes', 0))} open disputes worth "
                f"{inr(folio.get('open_amount', 0))} ("
                f"{inr(folio.get('expected_all', 0))} expected), and "
                f"{int(folio.get('promotions_measured', 0))} promotions measured.",
            ),
            section(
                "ranked",
                "What to act on, money to claim first",
                [
                    col("action", "Do this"),
                    col("kind", "Kind of amount"),
                    col("worth", "Worth", "money"),
                    col("sure", "How sure"),
                    col("source", "From"),
                    col("why", "Why"),
                ],
                shown,
                "The biggest few of each kind. The amounts are of different kinds, so they are not added up: expected "
                "recovery is money the open disputes may bring back, per month is what a "
                "promotion changes each month, and at risk is money that cannot be checked "
                "or may be wrong. Open a row for its evidence.",
            ),
            section(
                "rates",
                "How likely a dispute is to be won, by reason",
                [
                    col("reason", "Reason"),
                    col("won", "Won", "int"),
                    col("lost", "Lost", "int"),
                    col("start", "Starting rate", "pct"),
                    col("rate", "Rate used", "pct"),
                    col("basis", "Based on"),
                ],
                rates,
                learned_text,
            ),
        ]
        if shown
        else []
    )
    return _run_report(
        ctx,
        stats=stat_rows,
        sections=sections,
        note="Estimates to plan with, not findings: none of this changes a deduction, an "
        "amount or a filing, and a person still decides every dispute.",
        empty=""
        if shown
        else NO_RUN
        if ctx.run is None
        else "No opportunities found in this run.",
    )


def opportunity_detail(ctx: Context, key: str) -> Row | None:
    for r in _found(ctx).get("ranked", []):
        if r["key"] != key:
            continue
        return {
            "title": r["action"],
            "text": r["detail"],
            "columns": [
                col("source", "Source"),
                col("id", "Id"),
                col("quote", "Quote"),
            ],
            "rows": [
                {"source": e["source"], "id": e["id"], "quote": e.get("quote") or ""}
                for e in r["evidence"]
            ],
        }
    return None


# --- the statement's use case: run results and validation ------------------------------

ROUTES = (
    ("auto_filed", "Filed automatically"),
    ("analyst", "Analyst queue"),
    ("none", "Nothing to dispute"),
)
FILEABLE = ("invalid", "partial")
NO_DISPUTE = ("valid", "no_agreement", "insufficient_evidence")


def results(ctx: Context) -> Row:
    """What Runs, Results shows for the latest run: every deduction with its finding and route."""
    items = ctx.findings()
    by_route: dict[str, list[RunFinding]] = defaultdict(list)
    for f in items:
        by_route[f.route].append(f)
    auto = by_route.get("auto_filed", [])
    held = by_route.get("analyst", [])
    disputable = sum((f.disputable_amount for f in items), ZERO)

    def route_row(code: str, label: str) -> Row:
        found = by_route.get(code, [])
        return {
            "route": label,
            "deductions": len(found),
            "deducted": money(sum((f.amount_deducted for f in found), ZERO)),
            "disputable": money(sum((f.disputable_amount for f in found), ZERO)),
        }

    kinds: dict[tuple[str, str], list[RunFinding]] = defaultdict(list)
    for f in items:
        kinds[(f.finding, f.reason)].append(f)
    kind_rows: list[Row] = [
        {
            "finding": words(finding),
            "reason": words(reason),
            "deductions": len(found),
            "deducted": money(sum((f.amount_deducted for f in found), ZERO)),
            "disputable": money(sum((f.disputable_amount for f in found), ZERO)),
        }
        for (finding, reason), found in sorted(
            kinds.items(), key=lambda k: (-len(k[1]), k[0])
        )
    ]
    rows: list[Row] = [
        {
            "_key": f.deduction_id,
            "deduction": f.deduction_id,
            "retailer": ctx.retailer(f.retailer_id),
            "month": f.month,
            "agreements": ", ".join(f.agreement_ids) or "none",
            "deducted": money(f.amount_deducted),
            "finding": words(f.finding),
            "reason": words(f.reason),
            "disputable": money(f.disputable_amount),
            "route": dict(ROUTES).get(f.route, f.route),
            "held": _held(f.exception) if f.exception else "",
            "decidedBy": f.decided_by,
        }
        for f in items
    ]
    return _run_report(
        ctx,
        stats=[
            stat("Deductions", len(items)),
            stat("Filed automatically", len(auto)),
            stat("Held for the analyst", len(held)),
            stat("Nothing to dispute", len(by_route.get("none", []))),
            stat("Disputable", money(disputable), "money"),
        ],
        sections=[
            section(
                "routes",
                "Where each deduction went",
                [
                    col("route", "Route"),
                    col("deductions", "Deductions", "int"),
                    col("deducted", "Deducted", "money"),
                    col("disputable", "Disputable", "money"),
                ],
                [route_row(code, label) for code, label in ROUTES],
                "Filed automatically only when the finding is invalid or partial and the "
                "amount is within the filing limit; everything else that needs a person "
                "is in the analyst queue.",
            ),
            section(
                "findings",
                "Findings and reasons",
                [
                    col("finding", "Finding"),
                    col("reason", "Reason"),
                    col("deductions", "Deductions", "int"),
                    col("deducted", "Deducted", "money"),
                    col("disputable", "Disputable", "money"),
                ],
                kind_rows,
            ),
            section(
                "results",
                "Every deduction",
                [
                    col("deduction", "Deduction"),
                    col("retailer", "Retailer"),
                    col("month", "Month"),
                    col("agreements", "Agreements"),
                    col("deducted", "Deducted", "money"),
                    col("finding", "Finding"),
                    col("reason", "Reason"),
                    col("disputable", "Disputable", "money"),
                    col("route", "Route"),
                    col("held", "Held because"),
                    col("decidedBy", "Decided by"),
                ],
                rows,
                "The same rows as Runs, Results. Open a deduction for its calculation "
                "and the evidence behind it.",
            ),
        ]
        if rows
        else [],
    )


def results_detail(ctx: Context, key: str) -> Row | None:
    for f in ctx.findings():
        if f.deduction_id == key:
            return {
                "title": f"{f.deduction_id}: calculation and evidence",
                "text": f.calculation,
                "columns": [
                    col("source", "Source"),
                    col("id", "Id"),
                    col("quote", "Quote"),
                ],
                "rows": [
                    {
                        "source": e["source"],
                        "id": e["id"],
                        "quote": e.get("quote") or "",
                    }
                    for e in f.evidence
                ],
            }
    return None


def _decider_cited(f: RunFinding) -> bool:
    """The deciding item the statement asks an automatic filing to cite, beyond its agreements
    (those are checked apart): the earlier deduction for a duplicate, a visit for below
    compliance. The other reasons are decided by an agreement or amendment file."""
    sources = [(e.get("source"), e.get("id")) for e in f.evidence]
    if f.reason == "duplicate":
        return any(s == "deductions" and i != f.deduction_id for s, i in sources)
    if f.reason == "below_compliance":
        return any(s == "visits" for s, _ in sources)
    return True


def _checks(ctx: Context, items: list[RunFinding]) -> list[Row]:
    """The statement's rules that can be checked from the run alone, no answer key needed."""
    limit = ctx.dataset.filing_limit if ctx.dataset else None
    auto = [f for f in items if f.route == "auto_filed"]

    def cited(f: RunFinding) -> set[str]:
        return {e["id"] for e in f.evidence if e.get("source") == "agreements"}

    expected = (
        ctx.dataset.row_counts.get("deductions") if ctx.dataset is not None else None
    )
    checks: list[tuple[str, str, int | None]] = [
        (
            "Valid deductions filed automatically",
            "A valid deduction is never auto-filed",
            sum(1 for f in auto if f.finding == "valid"),
        ),
        (
            "Automatic filings that are not invalid or partial",
            "Only invalid or partial findings are filed",
            sum(1 for f in auto if f.finding not in FILEABLE),
        ),
        (
            "Automatic filings over the filing limit",
            "Disputable amount at most the limit in meta.json"
            + (f" (INR {limit:,.0f})" if limit is not None else ""),
            None
            if limit is None
            else sum(1 for f in auto if f.disputable_amount > limit),
        ),
        (
            "Automatic filings that do not cite every matched agreement",
            "An automatic filing cites every matched agreement",
            sum(1 for f in auto if not set(f.agreement_ids) <= cited(f)),
        ),
        (
            "Valid, no-agreement or insufficient-evidence rows with a reason or an amount",
            "These findings have an empty reason and an amount of 0",
            sum(
                1
                for f in items
                if f.finding in NO_DISPUTE and (f.reason or f.disputable_amount != 0)
            ),
        ),
        (
            "Invalid or partial findings with no amount to dispute",
            "Invalid and partial findings carry a disputable amount",
            sum(1 for f in items if f.finding in FILEABLE and f.disputable_amount <= 0),
        ),
        (
            "Invalid findings not disputed for the full amount",
            "Duplicate, outside dates, wrong stores and below compliance dispute the whole deduction",
            sum(
                1
                for f in items
                if f.finding == "invalid" and f.disputable_amount != f.amount_deducted
            ),
        ),
        (
            "Invalid or partial findings neither filed nor held",
            "An invalid or partial finding is filed within the limit, otherwise held for the analyst",
            sum(1 for f in items if f.finding in FILEABLE and f.route == "none"),
        ),
        (
            "No-agreement or insufficient-evidence findings not held",
            "No agreement and insufficient evidence always go to the analyst",
            sum(
                1
                for f in items
                if f.finding in ("no_agreement", "insufficient_evidence")
                and f.route != "analyst"
            ),
        ),
        (
            "Automatic filings without their deciding evidence",
            "A duplicate cites the earlier deduction; below compliance cites a visit",
            sum(1 for f in auto if not _decider_cited(f)),
        ),
        (
            "Deductions without a known route",
            "Every deduction is auto_filed, analyst or none",
            sum(1 for f in items if f.route not in dict(ROUTES)),
        ),
        (
            "Deductions of the dataset missing from the results",
            "results.json holds every deduction",
            None if not isinstance(expected, int) else max(expected - len(items), 0),
        ),
    ]
    rows: list[Row] = []
    for name, rule, broken in checks:
        rows.append(
            {
                "check": name,
                "rule": rule,
                "broken": broken,
                "result": "Not checked"
                if broken is None
                else ("Pass" if broken == 0 else "Fail"),
            }
        )
    return rows


def validation(ctx: Context) -> Row:
    """The checks behind the pass test: what the run itself shows, and what `make eval` scored
    against the answer key (read from research/scorecard.md; the service never reads the key)."""
    items = ctx.findings()
    sections: list[Row] = []
    stats: list[Row] = []
    if items:
        rows = _checks(ctx, items)
        passed = sum(1 for r in rows if r["result"] == "Pass")
        failed = sum(1 for r in rows if r["result"] == "Fail")
        stats += [stat("Checks passed", passed), stat("Checks failed", failed)]
        sections.append(
            section(
                "checks",
                "Checks on this run",
                [
                    col("check", "Check"),
                    col("rule", "Rule"),
                    col("broken", "Cases that break it", "int"),
                    col("result", "Result"),
                ],
                rows,
                "Worked out from this run's findings alone, with no answer key. A check "
                "that fails here means the run must not go live.",
            )
        )
    card = scorecard.read()
    note = ""
    if card is None:
        note = (
            "No scorecard yet. `make eval` scores a run against the answer key and writes "
            "research/scorecard.md; its pass test and tagged cases appear here after it."
        )
    else:
        mine = ctx.dataset.seed if ctx.dataset is not None else None
        same = (
            ""
            if card["seed"] is None or mine is None
            else (
                " It is the dataset of this run."
                if card["seed"] == mine
                else f" It was made on seed {card['seed']}; this run is on seed {mine}, so read it as the last evaluation, not this run."
            )
        )
        where = (
            f"Scored against the answer key by make eval on {card['data'] or 'the data folder'}"
            + (f" (seed {card['seed']})" if card["seed"] is not None else "")
            + (f", {card['generated']}" if card["generated"] else "")
            + f".{same}"
        )
        for part in card["sections"]:
            keys = [f"c{i}" for i in range(len(part["header"]))]
            columns = [col(k, h) for k, h in zip(keys, part["header"], strict=True)]
            body = [
                {k: v for k, v in zip(keys, cells, strict=False)}
                for cells in part["rows"]
            ]
            sections.append(
                section(
                    f"scorecard-{part['heading'].lower().replace(' ', '-')}",
                    part["title"],
                    columns,
                    body,
                    f"{where} {part['text']}",
                )
            )
            if part["heading"] == "Pass test":
                last = len(part["header"]) - 1
                passed = sum(1 for c in part["rows"] if c and c[last].upper() == "PASS")
                stats.append(stat(f"Pass-test lines met (of {len(body)})", passed))
    return _run_report(ctx, stats=stats, sections=sections, note=note) | {
        "empty": "" if sections else NO_RUN
    }


# --- one door -------------------------------------------------------------------------

Build = Callable[[Context], Row]
Detail = Callable[[Context, str], Row | None]
REPORTS: dict[str, tuple[Build, Detail]] = {
    "retailers": (retailers, retailer_detail),
    "queue": (queue, queue_detail),
    "ledger": (ledger, ledger_detail),
    "compliance": (compliance, compliance_detail),
    "agreements": (agreements, agreement_detail),
    "sales": (sales, sales_detail),
    "forecast": (forecast, forecast_detail),
    "roi": (roi, roi_detail),
    "reorder": (reorder, reorder_detail),
    "passthrough": (passthrough, passthrough_detail),
    "opportunities": (opportunities, opportunity_detail),
    "results": (results, results_detail),
    "validation": (validation, lambda ctx, key: None),
}


_BUILT: OrderedDict[tuple[Any, ...], Row] = OrderedDict()
_BUILT_LOCK = threading.Lock()
_BUILT_MAX = 128


def _inputs(db: Session, ctx: Context) -> tuple[Any, ...]:
    """What a report is made from: when none of it changed, the report is the same."""
    if ctx.dataset is None:
        return (None,)
    cases = db.execute(
        select(func.count(Case.id), func.max(Case.updated_at)).where(
            Case.dataset_id == ctx.dataset.id
        )
    ).one()
    disputes = db.execute(
        select(func.count(Dispute.id), func.max(Dispute.updated_at))
        .join(Case, Case.id == Dispute.case_id)
        .where(Case.dataset_id == ctx.dataset.id)
    ).one()
    users = db.execute(select(func.count(User.id), func.max(User.id))).one()
    kept: tuple[Any, ...] = ()
    if ctx.run is not None:
        # The run's own tables: a run made before they were kept has none
        kept = tuple(
            db.scalar(select(func.count()).where(table.run_id == ctx.run.id))
            for table in (RunFinding, RunCompliance, RunStoreCompliance, RunSalesLift)
        )
    return (
        scorecard.stamp(),
        ctx.dataset.id,
        ctx.dataset.as_of_date,
        ctx.run.id if ctx.run else None,
        ctx.current,
        tuple(cases),
        tuple(disputes),
        tuple(users),
        kept,
    )


def build(
    db: Session, config: Config, name: str, use_case_id: int | None
) -> Row | None:
    if name not in REPORTS:
        return None
    ctx = Context(db, config, use_case_id)
    key = (name, use_case_id, str(config.data_root), *_inputs(db, ctx))
    with _BUILT_LOCK:
        if key in _BUILT:
            _BUILT.move_to_end(key)
            return _BUILT[key]
    made = {"id": name, "title": REPORT_TITLES[name], **REPORTS[name][0](ctx)}
    with _BUILT_LOCK:
        _BUILT[key] = made
        while len(_BUILT) > _BUILT_MAX:
            _BUILT.popitem(last=False)
    return made


def detail(
    db: Session, config: Config, name: str, key: str, use_case_id: int | None
) -> Row | None:
    if name not in REPORTS:
        return None
    return REPORTS[name][1](Context(db, config, use_case_id), key)


def _cell(value: Any, type_: str) -> Any:
    if value is None:
        return ""
    if type_ == "time":
        return dt.datetime.fromtimestamp(value / 1000, dt.UTC).isoformat(
            timespec="seconds"
        )
    # A spreadsheet runs a cell that starts like a formula; free text must not.
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")):
        return f"'{value}"
    return value


def as_csv(report: Row, section_id: str | None) -> str | None:
    """One section of a report, every row. None when there is no such section."""
    found = [s for s in report["sections"] if section_id in (None, s["id"])]
    if not found:
        return None
    # The main list is the last section; a summary table comes before it.
    chosen = found[-1]
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow([c["label"] for c in chosen["columns"]])
    for row in chosen["rows"]:
        writer.writerow(
            [_cell(row.get(c["key"]), c["type"]) for c in chosen["columns"]]
        )
    return out.getvalue()
