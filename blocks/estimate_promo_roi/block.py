"""estimate_promo_roi: did each promotion earn back its fee?

For every agreement, the sales its stores made on the promoted products while it ran
are compared with what those same store-product pairs sell when no promotion covers
them (their own baseline). The baseline is scaled each week by a market index, made
from every pair that was not on promotion that week, so a market-wide rise or a season
is not credited to the promotion. The extra revenue, at the brand's gross margin, is set
against the fees paid for the same months.

Each agreement gets a return on its fee, how sure that verdict is, the revenue lost in
stores that did not run the promotion, and one recommendation from a closed list:
extend, keep, renegotiate, fix_execution or not_enough_data.

Supporting evidence only: this changes no finding, amount or route, and calls no model.
Every amount is worked out with Decimal.
"""

from __future__ import annotations

import datetime as dt
import math
from collections import defaultdict
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from contract.block import Block, BlockContext, BlockResult

Mechanic = Literal["display", "shelf_placement", "price_cut"]
Confidence = Literal["high", "medium", "low"]
Recommendation = Literal[
    "extend", "keep", "renegotiate", "fix_execution", "not_enough_data"
]
EvidenceSource = Literal["deductions", "visits", "stores", "agreements"]

CENT = Decimal("0.01")
ZERO = Decimal("0.00")
HUNDRED = Decimal(100)
COMPLIANCE = "kpi.store_month_compliance"
SCOPE = "kpi.promo_roi_scope"
TABLE = "kpi.promo_roi"


class Evidence(BaseModel):
    source: EvidenceSource
    id: str
    quote: str | None = None


class EffectiveTerms(BaseModel):
    """The fields of EffectiveTerms the estimate reads; others are ignored."""

    agreement_id: str
    retailer_id: str
    mechanic: Mechanic
    start: dt.date
    end: dt.date
    stores: list[str]
    products: list[str]
    monthly_fee: float
    source_file: dict[str, str] = Field(default_factory=dict)


class RoiEstimate(BaseModel):
    agreement_id: str
    retailer_id: str
    mechanic: Mechanic
    months: int
    weeks_measured: int
    coverage_pct: float
    revenue: float
    baseline_revenue: float
    incremental_revenue: float
    incremental_units: float
    lift_pct: float | None
    fee_paid: float
    incremental_margin: float
    roi_pct: float | None
    confidence: Confidence
    compliance_pct: float | None
    missed_revenue: float
    recommendation: Recommendation
    why: str
    evidence: list[Evidence]


class EstimatePromoRoiInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    agreements: list[EffectiveTerms]
    tables: dict[str, int] = Field(default_factory=dict)


class EstimatePromoRoiOutput(BaseModel):
    estimates: list[RoiEstimate]
    fee_total: float = 0.0
    incremental_revenue_total: float = 0.0
    missed_revenue_total: float = 0.0
    recommendations: dict[str, int] = Field(default_factory=dict)
    summary: str = ""


class EstimatePromoRoiSettings(BaseModel):
    gross_margin_pct: float = 100.0
    min_baseline_weeks: int = 4
    min_coverage_pct: float = 50.0
    adjust_for_market: bool = True
    min_market_pairs: int = 20
    market_passes: int = 4
    extend_min_roi_pct: float = 50.0
    execution_min_pct: float = 80.0
    confident_z: float = 2.0
    likely_z: float = 1.0
    max_evidence: int = 5


def money(value: Decimal) -> Decimal:
    return value.quantize(CENT)


def dec(value: Any) -> Decimal:
    """A number from the store as Decimal; None is zero."""
    return ZERO if value is None else Decimal(str(value))


def sql_text(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def write_scope(ctx: BlockContext, agreements: list[EffectiveTerms]) -> int:
    """One row per agreement, store and product it covers, built inside DuckDB."""
    rows = [
        f"({sql_text(a.agreement_id)}, {sql_text(s)}, {sql_text(p)}, "
        f"DATE '{a.start.isoformat()}', DATE '{a.end.isoformat()}')"
        for a in agreements
        for s in sorted(set(a.stores))
        for p in sorted(set(a.products))
    ]
    if not rows:
        return ctx.store.write_query(
            SCOPE,
            "SELECT CAST(NULL AS VARCHAR) AS agreement_id, CAST(NULL AS VARCHAR) AS "
            "store_id, CAST(NULL AS VARCHAR) AS product_id, CAST(NULL AS DATE) AS "
            "start_date, CAST(NULL AS DATE) AS end_date WHERE FALSE",
        )
    return ctx.store.write_query(
        SCOPE,
        "SELECT * FROM (VALUES "
        + ", ".join(rows)
        + ") AS t(agreement_id, store_id, product_id, start_date, end_date)",
    )


def promo_weeks(as_of: dt.date, s: EstimatePromoRoiSettings) -> str:
    """Every promoted pair-week up to as_of, with its pair's baseline and the market index.

    A pair's baseline comes from its own weeks that no agreement covers. Its quiet weeks
    are fitted as level x week index: each pair's level, and each week's index from what
    the pairs with no promotion that week sold over their levels. The two are estimated in
    turn (`market_passes` times), because a plain average is pulled by the very weeks the
    index should explain. A promoted week then expects the pair's level times its week's
    index, so a season or a market-wide rise is not credited to the promotion."""
    passes = s.market_passes if s.adjust_for_market else 0
    fit = [
        """
    level0 AS (
        SELECT store_id, product_id, COUNT(*) AS n, AVG(units) AS units
        FROM tagged WHERE agreement_id IS NULL GROUP BY 1, 2
    )"""
    ]
    for k in range(1, passes + 1):
        fit.append(
            f"""
    market{k} AS (
        SELECT t.week, SUM(t.units) / NULLIF(SUM(p.units), 0) AS idx, COUNT(*) AS pairs
        FROM tagged t JOIN level{k - 1} p USING (store_id, product_id)
        WHERE t.agreement_id IS NULL AND p.n >= {s.min_baseline_weeks}
        GROUP BY 1
    ),
    weekly{k} AS (
        SELECT week,
               CASE WHEN pairs >= {s.min_market_pairs} AND idx > 0 THEN idx ELSE 1.0 END
               AS idx
        FROM market{k}
    ),
    level{k} AS (
        SELECT t.store_id, t.product_id, COUNT(*) AS n,
               AVG(t.units / COALESCE(w.idx, 1.0)) AS units
        FROM tagged t LEFT JOIN weekly{k} w USING (week)
        WHERE t.agreement_id IS NULL GROUP BY 1, 2
    )"""
        )
    weekly = (
        f"weekly AS (SELECT week, idx FROM weekly{passes})"
        if passes
        else "weekly AS (SELECT DISTINCT week, 1.0 AS idx FROM tagged)"
    )
    return f"""
    WITH sales AS (
        SELECT week, store_id, product_id, units, price
        FROM clean.sales_weekly WHERE week <= DATE '{as_of.isoformat()}'
    ),
    tagged AS (
        SELECT s.week, s.store_id, s.product_id, s.units, s.price,
               MIN(sc.agreement_id) AS agreement_id
        FROM sales s LEFT JOIN {SCOPE} sc
          ON s.store_id = sc.store_id AND s.product_id = sc.product_id
         AND s.week BETWEEN sc.start_date AND sc.end_date
        GROUP BY ALL
    ),{",".join(fit)},
    {weekly},
    base AS (
        SELECT t.store_id, t.product_id, COUNT(*) AS n,
               AVG(t.units / COALESCE(w.idx, 1.0)) AS units,
               COALESCE(STDDEV_SAMP(t.units / COALESCE(w.idx, 1.0)), 0) AS sd,
               AVG(t.price) AS price
        FROM tagged t LEFT JOIN weekly w USING (week)
        WHERE t.agreement_id IS NULL GROUP BY 1, 2
    )
    SELECT t.agreement_id, t.store_id, t.product_id, t.week,
           strftime(t.week, '%Y-%m') AS month, t.units, t.price,
           COALESCE(b.n, 0) >= {s.min_baseline_weeks} AS measured,
           b.units AS base_units, b.sd AS base_sd, b.price AS base_price,
           COALESCE(w.idx, 1.0) AS idx
    FROM tagged t
    LEFT JOIN base b USING (store_id, product_id)
    LEFT JOIN weekly w USING (week)
    WHERE t.agreement_id IS NOT NULL
    """


def by_store_month(as_of: dt.date, s: EstimatePromoRoiSettings) -> str:
    """The promoted weeks summed per agreement, month and store (measured pairs only)."""
    return f"""
    SELECT agreement_id, month, store_id,
           COUNT(*) AS weeks,
           COUNT(*) FILTER (WHERE measured) AS weeks_measured,
           SUM(CAST(units * price AS DECIMAL(18, 2))) FILTER (WHERE measured) AS revenue,
           SUM(base_units * idx * base_price) FILTER (WHERE measured) AS baseline_revenue,
           SUM(units) FILTER (WHERE measured) AS units,
           SUM(base_units * idx) FILTER (WHERE measured) AS baseline_units,
           SUM(POWER(base_sd * idx * base_price, 2)) FILTER (WHERE measured) AS variance
    FROM ({promo_weeks(as_of, s)})
    GROUP BY 1, 2, 3
    """


def coverage(as_of: dt.date, s: EstimatePromoRoiSettings) -> str:
    """Per agreement: the pairs it covers that sold while it ran, and how many had a baseline."""
    return f"""
    SELECT agreement_id,
           COUNT(DISTINCT store_id || '|' || product_id) AS pairs,
           COUNT(DISTINCT store_id || '|' || product_id) FILTER (WHERE measured) AS measured
    FROM ({promo_weeks(as_of, s)})
    GROUP BY 1
    """


def confidence_of(z: float | None, s: EstimatePromoRoiSettings) -> Confidence:
    if z is None:
        return "low"
    if abs(z) >= s.confident_z:
        return "high"
    if abs(z) >= s.likely_z:
        return "medium"
    return "low"


def pct_of(part: Decimal, whole: Decimal) -> float | None:
    return float((part / whole * HUNDRED).quantize(Decimal("0.1"))) if whole else None


def inr(value: Decimal) -> str:
    return f"INR {value:,.0f}"


class EstimatePromoRoi(Block[EstimatePromoRoiInput, EstimatePromoRoiOutput]):
    name = "estimate_promo_roi"
    input_model = EstimatePromoRoiInput
    output_model = EstimatePromoRoiOutput
    settings_model = EstimatePromoRoiSettings

    def run(
        self, inputs: EstimatePromoRoiInput, ctx: BlockContext
    ) -> BlockResult[EstimatePromoRoiOutput]:
        s = EstimatePromoRoiSettings.model_validate(ctx.settings)
        margin = Decimal(str(s.gross_margin_pct)) / HUNDRED
        as_of = dt.date.fromisoformat(
            str((ctx.store.meta or {}).get("as_of_date") or dt.date.today())
        )
        write_scope(ctx, inputs.agreements)

        cells: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in ctx.store.query(by_store_month(as_of, s)):
            cells[row["agreement_id"]].append(row)
        pairs = {r["agreement_id"]: r for r in ctx.store.query(coverage(as_of, s))}
        compliance: dict[tuple[str, str, str], dict[str, Any]] = {}
        if COMPLIANCE in ctx.store.tables():
            for row in ctx.store.query(
                f"SELECT agreement_id, month, store_id, visits, complies, visit_ids "
                f"FROM {COMPLIANCE}"
            ):
                key = (row["agreement_id"], row["month"], row["store_id"])
                compliance[key] = row
        else:
            ctx.note(f"{COMPLIANCE} not found: compliance and missed revenue unknown")

        estimates = [
            self._estimate(a, cells[a.agreement_id], pairs.get(a.agreement_id),
                           compliance, margin, s)
            for a in sorted(inputs.agreements, key=lambda a: a.agreement_id)
        ]  # fmt: skip
        for e in estimates:
            ctx.decide(e.agreement_id, e.recommendation, e.why)

        if estimates:
            ctx.store.write(
                TABLE, [e.model_dump(exclude={"evidence"}) for e in estimates]
            )

        fee_total = sum((dec(e.fee_paid) for e in estimates), ZERO)
        inc_total = sum((dec(e.incremental_revenue) for e in estimates), ZERO)
        missed_total = sum((dec(e.missed_revenue) for e in estimates), ZERO)
        counts: dict[str, int] = defaultdict(int)
        for e in estimates:
            counts[e.recommendation] += 1
        summary = (
            f"{len(estimates)} agreements: fees {inr(fee_total)}, incremental revenue "
            f"{inr(inc_total)}, missed in non-complying stores {inr(missed_total)}; "
            + ", ".join(f"{n} {k}" for k, n in sorted(counts.items()))
        )
        ctx.note(summary)
        return ctx.result(
            EstimatePromoRoiOutput(
                estimates=estimates,
                fee_total=float(money(fee_total)),
                incremental_revenue_total=float(money(inc_total)),
                missed_revenue_total=float(money(missed_total)),
                recommendations=dict(counts),
                summary=summary,
            )
        )

    @staticmethod
    def _estimate(
        a: EffectiveTerms,
        rows: list[dict[str, Any]],
        pair_row: dict[str, Any] | None,
        compliance: dict[tuple[str, str, str], dict[str, Any]],
        margin: Decimal,
        s: EstimatePromoRoiSettings,
    ) -> RoiEstimate:
        measured = [r for r in rows if r["weeks_measured"]]
        months = sorted({r["month"] for r in measured})
        revenue = money(sum((dec(r["revenue"]) for r in measured), ZERO))
        baseline = money(sum((dec(r["baseline_revenue"]) for r in measured), ZERO))
        incremental = revenue - baseline
        units = sum((dec(r["units"]) for r in measured), ZERO)
        base_units = sum((dec(r["baseline_units"]) for r in measured), ZERO)
        variance = sum((float(r["variance"] or 0) for r in measured), 0.0)
        fee = money(dec(a.monthly_fee) * len(months))
        inc_margin = money(incremental * margin)
        roi = pct_of(inc_margin - fee, fee)
        spread = math.sqrt(variance) * float(margin)
        z = float(inc_margin - fee) / spread if spread > 0 else None
        confidence = confidence_of(z, s)
        cover = (
            float(pair_row["measured"]) / float(pair_row["pairs"]) * 100
            if pair_row and pair_row["pairs"]
            else 0.0
        )

        # Execution: visited store-months only (an unvisited store is unknown, not failed)
        kept: list[tuple[dict[str, Any], dict[str, Any]]] = []
        for r in measured:
            c = compliance.get((a.agreement_id, r["month"], r["store_id"]))
            if c is not None and (c["visits"] or 0) > 0:
                kept.append((r, c))
        complying = [r for r, c in kept if c["complies"]]
        failing = [(r, c) for r, c in kept if not c["complies"]]
        compliance_pct = round(len(complying) / len(kept) * 100, 1) if kept else None
        lift_base = sum((dec(r["baseline_revenue"]) for r in complying), ZERO)
        lift_gain = sum(
            (dec(r["revenue"]) - dec(r["baseline_revenue"]) for r in complying), ZERO
        )
        missed = ZERO
        if lift_base > 0 and lift_gain > 0:
            rate = lift_gain / lift_base
            for r, _ in failing:
                expected = dec(r["baseline_revenue"]) * rate
                actual = dec(r["revenue"]) - dec(r["baseline_revenue"])
                missed += max(expected - actual, ZERO)
        missed = money(missed)

        recommendation: Recommendation
        if not measured or cover < s.min_coverage_pct:
            recommendation = "not_enough_data"
            why = (
                f"Only {cover:.0f}% of its store-product pairs have {s.min_baseline_weeks} "
                "or more weeks without a promotion to compare with."
                if measured or pair_row
                else "No sales of its products in its stores while it ran."
            )
        elif (
            compliance_pct is not None
            and compliance_pct < s.execution_min_pct
            and missed > 0
        ):
            recommendation = "fix_execution"
            why = (
                f"Only {compliance_pct:.0f}% of visited store-months ran the {a.mechanic.replace('_', ' ')}; "
                f"stores that ran it sold more, so about {inr(missed)} was missed where it did not run."
            )
        elif roi is not None and roi >= s.extend_min_roi_pct and confidence != "low":
            recommendation = "extend"
            why = (
                f"Returned {roi:.0f}% on {inr(fee)} of fees ({confidence} confidence)."
            )
        elif roi is not None and roi < 0 and confidence != "low":
            recommendation = "renegotiate"
            why = (
                f"Extra margin of {inr(inc_margin)} did not cover {inr(fee)} of fees "
                f"({confidence} confidence)."
            )
        else:
            recommendation = "keep"
            why = (
                f"Return of {roi:.0f}% on {inr(fee)} of fees, not sure enough to change it."
                if roi is not None
                else "No fee to compare with."
            )

        evidence: list[Evidence] = []
        for term in ("monthly_fee", "start", "end"):
            file = a.source_file.get(term)
            if file and all(e.id != file for e in evidence):
                evidence.append(Evidence(source="agreements", id=file))
        if not evidence:
            evidence.append(Evidence(source="agreements", id=a.agreement_id))
        worst = sorted(
            failing,
            key=lambda rc: dec(rc[0]["revenue"]) - dec(rc[0]["baseline_revenue"]),
        )
        for r, c in worst:
            if len(evidence) >= s.max_evidence:
                break
            visit = str(c.get("visit_ids") or "").split("|")[0]
            if visit and all(e.id != visit for e in evidence):
                evidence.append(
                    Evidence(
                        source="visits",
                        id=visit,
                        quote=f"{r['store_id']} did not comply in {r['month']}",
                    )
                )

        return RoiEstimate(
            agreement_id=a.agreement_id,
            retailer_id=a.retailer_id,
            mechanic=a.mechanic,
            months=len(months),
            weeks_measured=int(sum(r["weeks_measured"] for r in measured)),
            coverage_pct=round(cover, 1),
            revenue=float(revenue),
            baseline_revenue=float(baseline),
            incremental_revenue=float(money(incremental)),
            incremental_units=float((units - base_units).quantize(Decimal("0.1"))),
            lift_pct=pct_of(incremental, baseline),
            fee_paid=float(fee),
            incremental_margin=float(inc_margin),
            roi_pct=roi,
            confidence=confidence,
            compliance_pct=compliance_pct,
            missed_revenue=float(missed),
            recommendation=recommendation,
            why=why,
            evidence=evidence,
        )
