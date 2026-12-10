"""forecast_recovery: for each deduction held for the analyst, what is likely to be recovered, and why.

The deductions that go to the analyst queue (over the filing limit, no agreement, not enough
evidence, undecided, or a check that did not agree) each get an estimate: the amount likely to be
recovered, the range it could fall in, how sure the rules are, the most likely reason, and a one
line explanation built from the evidence (for example "A004_amend_1 changed the end date to
2026-02-28, so March is outside the agreement"). A person still decides every one of these.

All amounts are worked out with ``Decimal`` from what the rules already found. Nothing here
changes a finding or a route, and no model is called. The confidence weights are settings: they
turn "how sure" into a number for the total and are meant to be set from past dispute outcomes.
"""

from __future__ import annotations

import datetime as dt
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from contract.block import Block, BlockContext, BlockResult

FindingValue = Literal[
    "valid", "invalid", "partial", "no_agreement", "insufficient_evidence"
]
ReasonValue = Literal[
    "duplicate", "outside_dates", "wrong_stores", "below_compliance", "over_fee", ""
]
RouteValue = Literal["auto_filed", "analyst", "none"]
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
Confidence = Literal["high", "medium", "low"]
LikelyReason = Literal[
    "duplicate",
    "outside_dates",
    "wrong_stores",
    "below_compliance",
    "over_fee",
    "no_agreement",
    "nothing_to_recover",
]
CENT = Decimal("0.01")
ZERO = Decimal("0.00")


class Evidence(BaseModel):
    source: EvidenceSource
    id: str
    quote: str | None = None


class DeductionRecord(BaseModel):
    deduction_id: str
    retailer_id: str
    month: str
    date: dt.date
    agreement_ids: list[str]
    finding: FindingValue
    reason: ReasonValue
    disputable_amount: float
    route: RouteValue
    evidence: list[Evidence]
    exception: ExceptionReason | None = None
    decided_by: DecidedBy = "rules"
    deciding_file: str | None = None
    calculation: str = ""


class EffectiveTerms(BaseModel):
    """The fields of EffectiveTerms the forecast reads; others are ignored."""

    agreement_id: str
    retailer_id: str
    start: dt.date
    end: dt.date
    stores: list[str]
    monthly_fee: float
    threshold_pct: float


class Forecast(BaseModel):
    deduction_id: str
    exception: ExceptionReason | None
    amount_deducted: float
    likely_reason: LikelyReason
    likely_amount: float
    range_low: float
    range_high: float
    confidence: Confidence
    expected_amount: float
    why: str
    next_step: str


class ForecastRecoveryInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    records: list[DeductionRecord]
    agreements: list[EffectiveTerms]


class ForecastRecoveryOutput(BaseModel):
    forecasts: list[Forecast]
    held: int = 0
    likely_total: float = 0.0
    expected_total: float = 0.0
    summary: str = ""


class ForecastRecoverySettings(BaseModel):
    high_weight: float = 1.0
    medium_weight: float = 0.75
    low_weight: float = 0.4


def money(value: Decimal) -> Decimal:
    return value.quantize(CENT, ROUND_HALF_UP)


def month_number(day: dt.date) -> int:
    return day.year * 12 + day.month


# What each way of being held means for the person who picks the case up.
NEXT_STEP: dict[str, str] = {
    "OVER_LIMIT": "Over the automatic filing limit: an analyst files it.",
    "PER_RUN_CAP": "Held only by the per-run filing cap: file it in the next run or by hand.",
    "AGENT_CAP": "The agent did not reach it this run: check the match, then file.",
    "AGENT_UNDECIDED": "The agent could not settle it: read the reference and the evidence.",
    "MATCH_UNCLEAR": "The reference could not be matched with confidence: confirm the agreement.",
    "TERMS_NEEDS_REVIEW": "An agreement file was not fully readable: confirm its terms.",
    "MODEL_ERROR": "A model step failed: the rule finding stands, confirm it.",
    "EVIDENCE_CHECK_FAILED": "A check did not agree with the finding: re-check before filing.",
    "INSUFFICIENT_EVIDENCE": "Ask for visit reports of the stores not yet visited.",
    "NO_AGREEMENT": "Ask the key account manager whether an agreement exists.",
}


def _why_found(r: DeductionRecord, terms: dict[str, EffectiveTerms]) -> str:
    """One line on why the rules found what they found, from the evidence they cite."""
    file = r.deciding_file or ""
    amended = "_amend_" in file
    first = terms.get(r.agreement_ids[0]) if r.agreement_ids else None
    if r.reason == "duplicate":
        earlier = [
            e.id
            for e in r.evidence
            if e.source == "deductions" and e.id != r.deduction_id
        ]
        return (
            f"Repeats {', '.join(earlier)} (same agreement and month)."
            if earlier
            else "Repeats an earlier deduction (same agreement and month)."
        )
    if r.reason == "outside_dates":
        if first is None:
            return f"{r.month} is outside the agreement's dates."
        span = f"{first.start} to {first.end}"
        return (
            f"{file} sets the agreement's dates to {span}, so {r.month} is outside them."
            if amended
            else f"{first.agreement_id} runs {span}, so {r.month} is outside it."
        )
    if r.reason == "wrong_stores":
        cited = [e.id for e in r.evidence if e.source == "stores"]
        names = ", ".join(cited) if cited else "some cited stores"
        where = f" ({file} sets the stores)" if amended else ""
        return (
            f"{names} {'is' if len(cited) == 1 else 'are'} not in the agreement{where}."
        )
    if r.reason == "over_fee":
        return f"The deduction is more than the monthly fee: {r.calculation}."
    return r.calculation or "Decided by the finding rules."


def _confidence(r: DeductionRecord) -> Confidence:
    if r.exception in ("OVER_LIMIT", "PER_RUN_CAP"):
        return "high"
    if r.exception in ("AGENT_CAP", "AGENT_UNDECIDED", "MATCH_UNCLEAR", "MODEL_ERROR"):
        return "medium"
    return "low"


def _thin(
    r: DeductionRecord,
    deducted: Decimal,
    month: str,
    terms: dict[str, EffectiveTerms],
    compliance: dict[tuple[str, str], dict[str, Any]],
) -> tuple[LikelyReason, Decimal, str]:
    """Not enough visits: what the visited stores suggest, and the most that could be recovered."""
    rows = [compliance[(a, month)] for a in r.agreement_ids if (a, month) in compliance]
    if not rows:
        return "nothing_to_recover", ZERO, "There are too few visit reports to judge."
    row = next(
        (x for x in rows if int(x["stores_visited"]) * 2 < int(x["stores_in_scope"])),
        rows[0],
    )
    visited, scope = int(row["stores_visited"]), int(row["stores_in_scope"])
    complying, need = int(row["stores_complying"]), float(row["threshold_pct"])
    seen = (
        f"Only {visited} of {scope} stores {'was' if visited == 1 else 'were'} visited"
    )
    if visited and complying * 100 < need * visited:
        return (
            "below_compliance",
            deducted,
            f"{seen}; {complying} of those {visited} complied, under the {need:g}% "
            "agreed, so it would be below compliance if the other stores are alike.",
        )
    fee = sum(
        (Decimal(str(terms[a].monthly_fee)) for a in r.agreement_ids if a in terms),
        ZERO,
    )
    if deducted > fee:
        return (
            "over_fee",
            money(deducted - fee),
            f"{seen}; the visited stores comply, but the deduction is more than the fee, "
            "so at least the excess is recoverable.",
        )
    return (
        "nothing_to_recover",
        ZERO,
        f"{seen}; the visited stores comply and the deduction is within the fee.",
    )


def _no_agreement(
    r: DeductionRecord, period: dt.date, retailer: str, terms: list[EffectiveTerms]
) -> str:
    """The nearest agreement of the retailer for the month, if there is one."""
    month = month_number(period)
    near = [
        t.agreement_id
        for t in terms
        if t.retailer_id == retailer
        and month_number(t.start) <= month <= month_number(t.end)
    ]
    if near:
        return (
            f"No agreement is named or fits the stores cited; {', '.join(sorted(near)[:3])} "
            f"is in force for {r.month} and may be the one meant."
        )
    return (
        f"No agreement of this retailer covers {r.month}; if none exists the whole "
        "deduction is unearned."
    )


class ForecastRecovery(Block[ForecastRecoveryInput, ForecastRecoveryOutput]):
    name = "forecast_recovery"
    input_model = ForecastRecoveryInput
    output_model = ForecastRecoveryOutput
    settings_model = ForecastRecoverySettings

    def run(
        self, inputs: ForecastRecoveryInput, ctx: BlockContext
    ) -> BlockResult[ForecastRecoveryOutput]:
        s = ForecastRecoverySettings.model_validate(ctx.settings)
        weight = {
            "high": Decimal(str(s.high_weight)),
            "medium": Decimal(str(s.medium_weight)),
            "low": Decimal(str(s.low_weight)),
        }
        terms = {t.agreement_id: t for t in inputs.agreements}
        deducted = {
            str(row["deduction_id"]): row
            for row in ctx.store.query(
                "SELECT deduction_id, amount, period_start FROM clean.deductions"
            )
        }
        compliance: dict[tuple[str, str], dict[str, Any]] = {}
        if "kpi.agreement_month_compliance" in ctx.store.tables():
            for row in ctx.store.query(
                "SELECT agreement_id, month, stores_in_scope, stores_visited, "
                "stores_complying, threshold_pct FROM kpi.agreement_month_compliance"
            ):
                compliance[(row["agreement_id"], row["month"])] = row
        out: list[Forecast] = []
        likely_total = expected_total = ZERO
        for r in inputs.records:
            if r.route != "analyst":
                continue
            ded = deducted.get(r.deduction_id)
            if ded is None:
                continue
            amount = money(Decimal(str(ded["amount"])))
            low = ZERO
            reason: LikelyReason
            if r.finding in ("invalid", "partial"):
                reason = r.reason or "nothing_to_recover"
                likely = money(Decimal(str(r.disputable_amount)))
                high = likely
                confidence = _confidence(r)
                low = likely if confidence == "high" else ZERO
                why = _why_found(r, terms)
            elif r.finding == "insufficient_evidence":
                reason, high, why = _thin(r, amount, r.month, terms, compliance)
                likely, confidence = high, "low"
            elif r.finding == "no_agreement":
                reason, high, confidence = "no_agreement", amount, "low"
                likely = ZERO  # unknown until an agreement is found
                why = _no_agreement(
                    r, ded["period_start"], r.retailer_id, inputs.agreements
                )
            else:  # valid, held only because a check or the agent could not settle it
                reason, likely, high, confidence = (
                    "nothing_to_recover",
                    ZERO,
                    ZERO,
                    "medium",
                )
                why = "The rules found nothing to dispute; it is held only for a second look."
            expected = money(high * weight[confidence])
            out.append(
                Forecast(
                    deduction_id=r.deduction_id,
                    exception=r.exception,
                    amount_deducted=float(amount),
                    likely_reason=reason,
                    likely_amount=float(likely),
                    range_low=float(low),
                    range_high=float(high),
                    confidence=confidence,
                    expected_amount=float(expected),
                    why=why,
                    next_step=NEXT_STEP.get(r.exception or "", "A person decides."),
                )
            )
            likely_total += likely
            expected_total += expected
        by_id = {r.deduction_id: r for r in inputs.records}
        if out:  # a table cannot be built from no rows
            ctx.store.write(
                "kpi.recovery_forecast",
                [
                    {
                        "deduction_id": f.deduction_id,
                        "retailer_id": by_id[f.deduction_id].retailer_id,
                        "month": by_id[f.deduction_id].month,
                        "held_because": f.exception or "",
                        "likely_reason": f.likely_reason,
                        "confidence": f.confidence,
                        "amount_deducted": f.amount_deducted,
                        "likely_amount": f.likely_amount,
                        "range_low": f.range_low,
                        "range_high": f.range_high,
                        "expected_amount": f.expected_amount,
                    }
                    for f in out
                ],
            )
        summary = (
            f"{len(out)} held cases: about {money(expected_total)} expected to be recovered "
            f"({money(likely_total)} where the rules already found it)"
        )
        ctx.note(summary)
        return ctx.result(
            ForecastRecoveryOutput(
                forecasts=out,
                held=len(out),
                likely_total=float(money(likely_total)),
                expected_total=float(money(expected_total)),
                summary=summary,
            )
        )
