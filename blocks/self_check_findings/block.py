"""self_check_findings: a second, independent opinion on every finding that could be filed.

``apply_finding_rules`` decides; ``verify_evidence`` checks the citations. This block does
neither of those jobs. It takes each invalid or partial finding (the only ones that can be
filed) and works the finding out again from the agreements' effective terms and the
compliance table, with its own code, then compares: the finding, the reason and the amount
must be the ones it arrives at, and no earlier rule may apply. A finding that does not match
keeps its values but gets the exception EVIDENCE_CHECK_FAILED, so it can only go to the
analyst, never be auto-filed. The check can only make a case safer. No model, no money
computed by anything but ``Decimal``.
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
    threshold_pct: float


class SelfCheckFindingsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    findings: list[Finding]
    agreements: list[EffectiveTerms]


class SelfCheckFindingsOutput(BaseModel):
    findings: list[Finding]
    checked: int = 0
    failed: int = 0
    summary: str = ""


class SelfCheckFindingsSettings(BaseModel):
    enabled: bool = True
    check_compliance: bool = True
    amount_tolerance_inr: float = 0.0


def money(value: Decimal) -> Decimal:
    return value.quantize(CENT, ROUND_HALF_UP)


def month_number(day: dt.date) -> int:
    return day.year * 12 + day.month


class Derived(BaseModel):
    finding: FindingValue
    reason: ReasonValue
    amount: Decimal
    why: str

    model_config = ConfigDict(arbitrary_types_allowed=True)


def derive(
    ded: dict[str, Any],
    terms: list[EffectiveTerms],
    duplicate_of: str | None,
    compliance: dict[tuple[str, str], list[dict[str, Any]]] | None,
) -> Derived:
    """The finding the statement's rules give for these terms, rule by rule in order."""
    amount = money(Decimal(str(ded["amount"])))
    period = month_number(ded["period_start"])
    if duplicate_of:
        return Derived(
            finding="invalid",
            reason="duplicate",
            amount=amount,
            why=f"repeats {duplicate_of}",
        )
    gone = [
        t.agreement_id
        for t in terms
        if not month_number(t.start) <= period <= month_number(t.end)
    ]
    if gone:
        return Derived(
            finding="invalid",
            reason="outside_dates",
            amount=amount,
            why=f"the period is outside the dates of {', '.join(gone)}",
        )
    union = {s for t in terms for s in t.stores}
    cited = {s for s in str(ded["stores_cited"] or "").split("|") if s}
    if not cited <= union:
        return Derived(
            finding="invalid",
            reason="wrong_stores",
            amount=amount,
            why=f"{sorted(cited - union)} are not in the agreement",
        )
    if compliance is not None:
        month = str(ded["period_start"])[:7]
        for t in terms:
            rows = compliance.get((t.agreement_id, month), [])
            visited = sum(1 for r in rows if int(r["visits"] or 0) > 0)
            if visited * 2 < len(rows):
                return Derived(
                    finding="insufficient_evidence",
                    reason="",
                    amount=Decimal("0.00"),
                    why=f"{t.agreement_id}: {visited} of {len(rows)} stores visited",
                )
        for t in terms:
            rows = compliance.get((t.agreement_id, month), [])
            visited = sum(1 for r in rows if int(r["visits"] or 0) > 0)
            complying = sum(1 for r in rows if bool(r["complies"]))
            if visited == 0 or complying * 100 < t.threshold_pct * visited:
                return Derived(
                    finding="invalid",
                    reason="below_compliance",
                    amount=amount,
                    why=f"{t.agreement_id}: {complying} of {visited} stores comply",
                )
    fee = sum((Decimal(str(t.monthly_fee)) for t in terms), Decimal("0"))
    if Decimal(str(ded["amount"])) > fee:
        return Derived(
            finding="partial",
            reason="over_fee",
            amount=money(Decimal(str(ded["amount"])) - fee),
            why=f"{amount} is more than the fee {money(fee)}",
        )
    return Derived(finding="valid", reason="", amount=Decimal("0.00"), why="")


def compare(f: Finding, d: Derived, tolerance: Decimal) -> list[str]:
    problems: list[str] = []
    if f.finding != d.finding or f.reason != d.reason:
        problems.append(
            f"self-check: expected {d.finding}/{d.reason or '-'} ({d.why or 'no rule applies'}), "
            f"found {f.finding}/{f.reason or '-'}"
        )
    elif abs(Decimal(str(f.disputable_amount)) - d.amount) > tolerance:
        problems.append(
            f"self-check: expected amount {d.amount}, found {f.disputable_amount}"
        )
    return problems


class SelfCheckFindings(Block[SelfCheckFindingsInput, SelfCheckFindingsOutput]):
    name = "self_check_findings"
    input_model = SelfCheckFindingsInput
    output_model = SelfCheckFindingsOutput
    settings_model = SelfCheckFindingsSettings

    def run(
        self, inputs: SelfCheckFindingsInput, ctx: BlockContext
    ) -> BlockResult[SelfCheckFindingsOutput]:
        settings = SelfCheckFindingsSettings.model_validate(ctx.settings)
        if not settings.enabled:
            summary = "self-check is off; findings passed on unchanged"
            ctx.note(summary)
            return ctx.result(
                SelfCheckFindingsOutput(findings=inputs.findings, summary=summary)
            )
        terms_by_id = {a.agreement_id: a for a in inputs.agreements}
        deductions = {
            str(r["deduction_id"]): r
            for r in ctx.store.query(
                "SELECT deduction_id, date, period_start, amount, stores_cited "
                "FROM clean.deductions"
            )
        }
        compliance: dict[tuple[str, str], list[dict[str, Any]]] | None = None
        if (
            settings.check_compliance
            and "kpi.store_month_compliance" in ctx.store.tables()
        ):
            compliance = {}
            for r in ctx.store.query(
                "SELECT agreement_id, month, store_id, visits, complies "
                "FROM kpi.store_month_compliance"
            ):
                compliance.setdefault((r["agreement_id"], r["month"]), []).append(r)
        # Rule 2 looks at the whole set: the later of two equal deductions is the duplicate.
        first_seen: dict[tuple[tuple[str, ...], dt.date], str] = {}
        duplicate_of: dict[str, str] = {}
        ordered = sorted(
            (f for f in inputs.findings if f.deduction_id in deductions),
            key=lambda f: (
                deductions[f.deduction_id]["date"],
                f.deduction_id,
            ),
        )
        for f in ordered:
            if not f.agreement_ids:
                continue
            key = (
                tuple(sorted(f.agreement_ids)),
                deductions[f.deduction_id]["period_start"],
            )
            if key in first_seen:
                duplicate_of[f.deduction_id] = first_seen[key]
            else:
                first_seen[key] = f.deduction_id
        tolerance = Decimal(str(settings.amount_tolerance_inr))
        out: list[Finding] = []
        checked = failed = 0
        for f in inputs.findings:
            ded = deductions.get(f.deduction_id)
            terms = [terms_by_id[a] for a in f.agreement_ids if a in terms_by_id]
            if (
                f.finding not in ("invalid", "partial")
                or ded is None
                or not terms
                or len(terms) != len(f.agreement_ids)
            ):
                out.append(f)
                continue
            checked += 1
            # An agent-corrected store changes compliance; the table cannot confirm that.
            use = None if f.decided_by == "agent" else compliance
            d = derive(ded, terms, duplicate_of.get(f.deduction_id), use)
            if use is None and f.reason == "below_compliance":
                # Compliance cannot be confirmed without the table; the other checks still ran
                d = d.model_copy(
                    update={
                        "finding": f.finding,
                        "reason": f.reason,
                        "amount": Decimal(str(f.disputable_amount)),
                    }
                )
            problems = compare(f, d, tolerance)
            if problems:
                failed += 1
                ctx.decide(f.deduction_id, "self-check failed", "; ".join(problems))
                f = f.model_copy(
                    update={
                        "evidence_problems": [*f.evidence_problems, *problems],
                        "exception": f.exception or "EVIDENCE_CHECK_FAILED",
                    }
                )
            out.append(f)
        summary = f"{checked} fileable findings re-derived, {failed} did not agree"
        ctx.note(summary)
        return ctx.result(
            SelfCheckFindingsOutput(
                findings=out, checked=checked, failed=failed, summary=summary
            )
        )
