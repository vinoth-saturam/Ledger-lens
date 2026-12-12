"""detect_deduction_anomalies: which retailers' deductions have turned unusual, and how much is at stake.

For each retailer and month in the last few months of the data, the share of its deductions that the
rules found invalid or partial is compared with the same retailer's own earlier months, and so is the
amount that could be disputed. A retailer is flagged when the share, or the amount, is several times
what it usually is, and only when there are enough deductions and enough flagged ones for the jump to
mean something. Each flag names the month, the numbers behind it, the reason that appears most, and
the deductions to look at first.

A ratio alone over-flags small months (3 of 5 against a usual 20% is "3 times" and is easily chance), so a
jump in the invalid share must also be statistically unusual: the chance of seeing at least this many
invalid or partial deductions out of the month's deductions if the retailer were behaving as usual
(a binomial tail probability) must be at most ``max_p_value``. The amount test has no such
distribution and keeps its ratio and minimum amount.

It reads the findings the rules already made. It changes no finding, amount or route, calls no model,
and works every amount out with ``Decimal``. A flag is a prompt for a person (or the key account
manager) to look at a retailer, not a decision about any deduction.
"""

from __future__ import annotations

import datetime as dt
import math
from collections import Counter
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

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
Kind = Literal["invalid_rate_up", "disputable_amount_up"]
Confidence = Literal["high", "medium", "low"]
CENT = Decimal("0.01")
ZERO = Decimal("0.00")


class Evidence(BaseModel):
    source: EvidenceSource
    id: str
    quote: str | None = None


class DeductionRecord(BaseModel):
    """The fields of DeductionRecord this block reads; others are ignored."""

    deduction_id: str
    retailer_id: str
    month: str
    date: dt.date
    agreement_ids: list[str]
    finding: FindingValue
    reason: ReasonValue
    disputable_amount: float
    route: RouteValue
    evidence: list[Evidence] = []


class Anomaly(BaseModel):
    retailer_id: str
    month: str
    kind: Kind
    deductions: int
    flagged: int
    rate_pct: float
    baseline_rate_pct: float
    rate_ratio: float
    p_value: float | None = None
    disputable_amount: float
    baseline_amount: float
    amount_ratio: float
    amount_at_stake: float
    top_reason: ReasonValue
    confidence: Confidence
    why: str
    deduction_ids: list[str]
    evidence: list[Evidence]


class DetectDeductionAnomaliesInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    records: list[DeductionRecord]


class DetectDeductionAnomaliesOutput(BaseModel):
    anomalies: list[Anomaly]
    retailers_flagged: int = 0
    amount_at_stake_total: float = 0.0
    months_checked: list[str] = []
    summary: str = ""


class DetectDeductionAnomaliesSettings(BaseModel):
    look_back_months: int = 3
    baseline_months: int = 6
    min_baseline_deductions: int = 20
    min_month_deductions: int = 5
    min_flagged: int = 3
    rate_floor_pct: float = 2.0
    jump_factor: float = 3.0
    max_p_value: float = 0.05
    amount_factor: float = 3.0
    min_amount: float = 50000.0
    max_evidence: int = 5


def money(value: Decimal) -> Decimal:
    return value.quantize(CENT, ROUND_HALF_UP)


def month_number(month: str) -> int:
    year, number = month.split("-")
    return int(year) * 12 + int(number) - 1


def _flagged(r: DeductionRecord) -> bool:
    return r.finding in ("invalid", "partial")


def _amount(rows: list[DeductionRecord]) -> Decimal:
    return sum((Decimal(str(r.disputable_amount)) for r in rows if _flagged(r)), ZERO)


def _pct(part: int, whole: int) -> Decimal:
    return Decimal(part) * 100 / Decimal(whole) if whole else ZERO


def binomial_tail(n: int, k: int, p: float) -> float:
    """P(X >= k) for X ~ Binomial(n, p): how likely this many or more flagged out of n by chance."""
    if k <= 0:
        return 1.0
    p = min(max(p, 0.0), 1.0)
    return min(
        1.0, sum(math.comb(n, i) * p**i * (1 - p) ** (n - i) for i in range(k, n + 1))
    )


def _confidence(prior_total: int, flagged: int) -> Confidence:
    if prior_total >= 60 and flagged >= 6:
        return "high"
    return "medium" if prior_total >= 30 else "low"


class DetectDeductionAnomalies(
    Block[DetectDeductionAnomaliesInput, DetectDeductionAnomaliesOutput]
):
    name = "detect_deduction_anomalies"
    input_model = DetectDeductionAnomaliesInput
    output_model = DetectDeductionAnomaliesOutput
    settings_model = DetectDeductionAnomaliesSettings

    def run(
        self, inputs: DetectDeductionAnomaliesInput, ctx: BlockContext
    ) -> BlockResult[DetectDeductionAnomaliesOutput]:
        s = DetectDeductionAnomaliesSettings.model_validate(ctx.settings)
        by_key: dict[tuple[str, int], list[DeductionRecord]] = {}
        for r in inputs.records:
            by_key.setdefault((r.retailer_id, month_number(r.month)), []).append(r)
        months = sorted({m for _, m in by_key})
        last = months[-1] if months else 0
        window = [m for m in months if m > last - s.look_back_months]
        floor = Decimal(str(s.rate_floor_pct))
        out: list[Anomaly] = []
        for retailer in sorted({r for r, _ in by_key}):
            for m in window:
                rows = by_key.get((retailer, m))
                if not rows:
                    continue
                before = [
                    r
                    for (who, n), group in by_key.items()
                    if who == retailer and m - s.baseline_months <= n < m
                    for r in group
                ]
                span = {month_number(r.month) for r in before}
                if len(before) < s.min_baseline_deductions or not span:
                    continue  # no usual to compare with
                flagged = [r for r in rows if _flagged(r)]
                rate = _pct(len(flagged), len(rows))
                usual = max(
                    _pct(len([r for r in before if _flagged(r)]), len(before)), floor
                )
                amount = _amount(rows)
                usual_amount = _amount(before) / Decimal(len(span))
                rate_ratio = rate / usual
                amount_ratio = amount / usual_amount if usual_amount else ZERO
                kind: Kind | None = None
                chance = binomial_tail(len(rows), len(flagged), float(usual) / 100)
                enough = (
                    len(rows) >= s.min_month_deductions
                    and len(flagged) >= s.min_flagged
                )
                if (
                    enough
                    and rate_ratio >= Decimal(str(s.jump_factor))
                    and chance <= s.max_p_value
                ):
                    kind = "invalid_rate_up"
                elif (
                    len(flagged) >= s.min_flagged
                    and amount >= Decimal(str(s.min_amount))
                    and (
                        (amount_ratio >= Decimal(str(s.amount_factor)))
                        if usual_amount
                        else True
                    )
                ):
                    kind = "disputable_amount_up"
                if kind is None:
                    continue
                reasons = Counter(r.reason for r in flagged if r.reason)
                top = reasons.most_common(1)[0][0] if reasons else ""
                first = sorted(
                    flagged, key=lambda r: (-r.disputable_amount, r.deduction_id)
                )
                month = rows[0].month
                if kind == "invalid_rate_up":
                    why = (
                        f"{len(flagged)} of {len(rows)} deductions in {month} were found "
                        f"invalid or partial ({rate:.0f}%), against {usual:.0f}% in the "
                        f"{len(span)} earlier month(s): {rate_ratio:.1f} times as many, "
                        f"and a chance of {chance:.2g} that it is just luck."
                    )
                else:
                    why = (
                        f"{money(amount)} could be disputed in {month}, against "
                        f"{money(usual_amount)} a month before: "
                        + (
                            f"{amount_ratio:.1f} times as much."
                            if usual_amount
                            else "none before."
                        )
                    )
                if top:
                    why += f" Most often: {top.replace('_', ' ')}."
                out.append(
                    Anomaly(
                        retailer_id=retailer,
                        month=month,
                        kind=kind,
                        deductions=len(rows),
                        flagged=len(flagged),
                        rate_pct=float(rate.quantize(CENT, ROUND_HALF_UP)),
                        baseline_rate_pct=float(usual.quantize(CENT, ROUND_HALF_UP)),
                        rate_ratio=float(rate_ratio.quantize(CENT, ROUND_HALF_UP)),
                        p_value=round(chance, 6) if kind == "invalid_rate_up" else None,
                        disputable_amount=float(money(amount)),
                        baseline_amount=float(money(usual_amount)),
                        amount_ratio=float(amount_ratio.quantize(CENT, ROUND_HALF_UP)),
                        amount_at_stake=float(money(amount)),
                        top_reason=top,
                        confidence=_confidence(len(before), len(flagged)),
                        why=why,
                        deduction_ids=[r.deduction_id for r in first],
                        evidence=[
                            Evidence(source="deductions", id=r.deduction_id)
                            for r in first[: s.max_evidence]
                        ],
                    )
                )
        out.sort(key=lambda a: (-a.amount_at_stake, a.retailer_id, a.month))
        total = sum((Decimal(str(a.amount_at_stake)) for a in out), ZERO)
        if out:  # a table cannot be built from no rows
            ctx.store.write(
                "kpi.deduction_anomalies",
                [
                    {
                        "retailer_id": a.retailer_id,
                        "month": a.month,
                        "kind": a.kind,
                        "deductions": a.deductions,
                        "flagged": a.flagged,
                        "rate_pct": a.rate_pct,
                        "baseline_rate_pct": a.baseline_rate_pct,
                        "amount_at_stake": a.amount_at_stake,
                        "confidence": a.confidence,
                    }
                    for a in out
                ],
            )
        flagged_retailers = len({a.retailer_id for a in out})
        summary = (
            f"{len(out)} unusual retailer-months ({flagged_retailers} retailers), "
            f"{money(total)} could be disputed in them"
            if out
            else "no retailer's deductions look unusual against its own history"
        )
        ctx.note(summary)
        return ctx.result(
            DetectDeductionAnomaliesOutput(
                anomalies=out,
                retailers_flagged=flagged_retailers,
                amount_at_stake_total=float(money(total)),
                months_checked=[f"{m // 12}-{m % 12 + 1:02d}" for m in window],
                summary=summary,
            )
        )
