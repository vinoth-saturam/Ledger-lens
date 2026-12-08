"""verify_evidence: check the system's own citations before anything can be filed.

For every finding: each cited id must exist (a deduction, visit, store, or agreement
file), each quote must really be in what it cites, every matched agreement's file must be
cited, and the evidence must support the rule that decided (the right deciding file, an
earlier deduction for a duplicate, a failing store's visit for below compliance, amounts
that add up). A finding that fails keeps its finding and amount but gets the exception
EVIDENCE_CHECK_FAILED, so it can only go to the analyst, never be auto-filed.
"""

from __future__ import annotations

import datetime as dt
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from contract.block import Block, BlockContext, BlockResult

FindingValue = Literal[
    "valid", "invalid", "partial", "no_agreement", "insufficient_evidence"
]
ReasonValue = Literal[
    "duplicate", "outside_dates", "wrong_stores", "below_compliance", "over_fee", ""
]
EvidenceSource = Literal["deductions", "visits", "stores", "agreements"]
ExceptionReason = Literal[
    "NO_AGREEMENT",
    "INSUFFICIENT_EVIDENCE",
    "MATCH_UNCLEAR",
    "TERMS_NEEDS_REVIEW",
    "AGENT_CAP",
    "AGENT_UNDECIDED",
    "MODEL_ERROR",
    "EVIDENCE_CHECK_FAILED",
    "OVER_LIMIT",
    "PER_RUN_CAP",
]
DecidedBy = Literal["rules", "agent", "fallback"]
TermName = Literal[
    "retailer_id",
    "stores",
    "cluster",
    "products",
    "mechanic",
    "start",
    "end",
    "monthly_fee",
    "threshold_pct",
    "shelf_share_pct",
    "promo_code",
]
CENT = Decimal("0.01")


class Evidence(BaseModel):
    source: EvidenceSource
    id: str
    quote: str | None = None


class Finding(BaseModel):
    deduction_id: str
    agreement_ids: list[str]
    finding: FindingValue
    reason: ReasonValue
    disputable_amount: float
    evidence: list[Evidence]
    deciding_rule: int | None = None
    deciding_file: str | None = None
    calculation: str = ""
    decided_by: DecidedBy = "rules"
    unclear: bool = False
    unclear_why: str = ""
    exception: ExceptionReason | None = None
    evidence_problems: list[str] = Field(default_factory=list)


class EffectiveTerms(BaseModel):
    """The fields of EffectiveTerms the check reads; others are ignored."""

    agreement_id: str
    start: dt.date
    end: dt.date
    stores: list[str]
    monthly_fee: float
    source_file: dict[TermName, str]


class VerifyEvidenceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    findings: list[Finding]
    agreements: list[EffectiveTerms]


class VerifyEvidenceOutput(BaseModel):
    findings: list[Finding]
    failed: int = 0
    summary: str = ""


class VerifyEvidenceSettings(BaseModel):
    folder: str = "agreements"
    check_quotes: bool = True


def norm(text: str) -> str:
    return " ".join(text.split()).lower()


def month_number(day: dt.date) -> int:
    return day.year * 12 + day.month


def money(value: Decimal) -> Decimal:
    return value.quantize(CENT, ROUND_HALF_UP)


class World:
    """What the citations are checked against."""

    def __init__(self, ctx: BlockContext, settings: VerifyEvidenceSettings) -> None:
        q = ctx.store.query
        self.deductions = {
            r["deduction_id"]: r for r in q("SELECT * FROM clean.deductions")
        }
        self.visits = {r["visit_id"]: r for r in q("SELECT * FROM clean.visits")}
        self.stores = {r["store_id"] for r in q("SELECT store_id FROM clean.stores")}
        self.files = {
            d["id"]: norm(d["text"]) for d in ctx.store.documents(settings.folder)
        }
        self.compliance: dict[tuple[str, str, str], bool] | None = None
        if "kpi.store_month_compliance" in ctx.store.tables():
            self.compliance = {
                (r["agreement_id"], r["month"], r["store_id"]): bool(r["complies"])
                for r in q(
                    "SELECT agreement_id, month, store_id, complies FROM kpi.store_month_compliance"
                )
            }


def exists_and_quoted(e: Evidence, w: World, check_quotes: bool) -> list[str]:
    problems: list[str] = []
    text: str | None
    if e.source == "deductions":
        row = w.deductions.get(e.id)
        text = norm(str(row["reference_text"] or "")) if row else None
    elif e.source == "visits":
        row = w.visits.get(e.id)
        text = norm(str(row["rep_notes"] or "")) if row else None
    elif e.source == "stores":
        text = "" if e.id in w.stores else None
    else:
        text = w.files.get(e.id)
    if text is None:
        return [f"cited {e.source} id {e.id} does not exist"]
    if check_quotes and e.quote and e.source != "stores" and norm(e.quote) not in text:
        problems.append(f"the quote cited for {e.source} {e.id} is not in it")
    return problems


def expected_files(
    f: Finding, terms: list[EffectiveTerms], ded: dict[str, Any]
) -> tuple[list[str], list[str]]:
    """(files that must be cited, problems found while working them out) for rules 3, 4, 7."""
    period = month_number(ded["period_start"])
    files: list[str] = []
    problems: list[str] = []
    for t in terms:
        if f.deciding_rule == 3:
            if month_number(t.start) <= period <= month_number(t.end):
                continue
            term: TermName = "start" if period < month_number(t.start) else "end"
        elif f.deciding_rule == 4:
            term = "stores" if "stores" in t.source_file else "cluster"
        else:
            term = "monthly_fee"
        file_id = t.source_file.get(term)
        if file_id is None:
            problems.append(f"{t.agreement_id} has no source file for {term}")
        else:
            files.append(file_id)
    return files, problems


def check_rule(
    f: Finding,
    terms: list[EffectiveTerms],
    ded: dict[str, Any],
    w: World,
    cited: set[tuple[str, str]],
) -> list[str]:
    problems: list[str] = []
    amount = Decimal(str(ded["amount"]))
    shown = Decimal(str(f.disputable_amount))
    period = month_number(ded["period_start"])
    month = str(ded["period_start"])[:7]
    fee = sum((Decimal(str(t.monthly_fee)) for t in terms), Decimal("0"))
    if f.finding in ("invalid", "partial") and not terms:
        return ["an invalid or partial finding must name an agreement"]
    undisputed = f.finding in ("valid", "no_agreement", "insufficient_evidence")
    if undisputed and (shown != 0 or f.reason != ""):
        problems.append(f"{f.finding} must have no reason and amount 0")
    full = ("duplicate", "outside_dates", "wrong_stores", "below_compliance")
    if f.reason in full and shown != money(amount):
        problems.append("an invalid finding disputes the full deduction amount")
    if f.reason == "over_fee" and (not amount > fee or shown != money(amount - fee)):
        problems.append("over_fee amount is not the deduction minus the fee")
    if f.reason in ("outside_dates", "wrong_stores", "over_fee"):
        files, found = expected_files(f, terms, ded)
        problems += found
        for file_id in files:
            if ("agreements", file_id) not in cited:
                problems.append(f"the deciding file {file_id} is not cited")
        if f.deciding_file not in files:
            problems.append(
                f"deciding_file {f.deciding_file} is not the file that set the term"
            )
    if f.reason == "outside_dates" and all(
        month_number(t.start) <= period <= month_number(t.end) for t in terms
    ):
        problems.append("the period is inside every agreement's dates")
    if f.reason == "wrong_stores":
        union = {s for t in terms for s in t.stores}
        cited_stores = {s for s in str(ded["stores_cited"] or "").split("|") if s}
        if cited_stores <= union:
            problems.append("every cited store is in the agreement")
    if f.reason == "duplicate":
        earlier = [
            e
            for src, e in cited
            if src == "deductions" and e != f.deduction_id and e in w.deductions
        ]
        ok = any(
            w.deductions[e]["period_start"] == ded["period_start"]
            and (w.deductions[e]["date"], e) < (ded["date"], f.deduction_id)
            for e in earlier
        )
        if not ok:
            problems.append("no earlier deduction with the same period is cited")
    if f.reason == "below_compliance":
        scope = {(t.agreement_id, s) for t in terms for s in t.stores}
        failing = False
        for src, vid in cited:
            visit = w.visits.get(vid) if src == "visits" else None
            if visit is None or str(visit["month"]) != month:
                continue
            for aid, store in scope:
                if store != visit["store_id"]:
                    continue
                if w.compliance is None or not w.compliance.get(
                    (aid, month, store), True
                ):
                    failing = True
        if not failing:
            problems.append(
                "no cited visit is to a non-complying store of the agreement in the month"
            )
    return problems


def verify(
    f: Finding, terms_by_id: dict[str, EffectiveTerms], w: World, check_quotes: bool
) -> list[str]:
    ded = w.deductions.get(f.deduction_id)
    if ded is None:
        return [f"deduction {f.deduction_id} does not exist"]
    problems: list[str] = []
    for e in f.evidence:
        problems += exists_and_quoted(e, w, check_quotes)
    cited: set[tuple[str, str]] = {(e.source, e.id) for e in f.evidence}
    if ("deductions", f.deduction_id) not in cited:
        problems.append("the deduction row itself is not cited")
    terms = [terms_by_id[a] for a in f.agreement_ids if a in terms_by_id]
    for aid in f.agreement_ids:
        if aid not in terms_by_id:
            problems.append(f"matched agreement {aid} is unknown")
        if ("agreements", aid) not in cited:
            problems.append(f"matched agreement {aid} is not cited")
    if not problems:
        problems += check_rule(f, terms, ded, w, cited)
    return problems


class VerifyEvidence(Block[VerifyEvidenceInput, VerifyEvidenceOutput]):
    name = "verify_evidence"
    input_model = VerifyEvidenceInput
    output_model = VerifyEvidenceOutput
    settings_model = VerifyEvidenceSettings

    def run(
        self, inputs: VerifyEvidenceInput, ctx: BlockContext
    ) -> BlockResult[VerifyEvidenceOutput]:
        settings = VerifyEvidenceSettings.model_validate(ctx.settings)
        world = World(ctx, settings)
        terms_by_id = {a.agreement_id: a for a in inputs.agreements}
        out: list[Finding] = []
        failed = 0
        for f in inputs.findings:
            problems = verify(f, terms_by_id, world, settings.check_quotes)
            if problems:
                failed += 1
                ctx.decide(f.deduction_id, "evidence check failed", "; ".join(problems))
                f = f.model_copy(
                    update={
                        "evidence_problems": problems,
                        "exception": f.exception or "EVIDENCE_CHECK_FAILED",
                    }
                )
            out.append(f)
        summary = f"{len(out)} findings checked, {failed} failed the evidence check"
        ctx.note(summary)
        return ctx.result(
            VerifyEvidenceOutput(findings=out, failed=failed, summary=summary)
        )
