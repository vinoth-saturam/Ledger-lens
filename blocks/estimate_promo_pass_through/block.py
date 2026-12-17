"""estimate_promo_pass_through: how much of the fee paid for a price cut reached the shopper.

A brand pays a retailer so that shoppers pay less. For every price-cut agreement this sets the
fee for the months measured against the discount shoppers really got in the covered stores: units
sold times the drop below the product's regular price. The regular price is the middle price the
same store charged for the product in weeks no price cut covered, or the list price when there
are too few such weeks. What the discount does not cover was paid but not passed on.

Part of that gap may already be claimable: in a month below the agreement's compliance threshold
the whole deduction can be disputed. So the gap is also given without those months, which is what
disputes cannot recover and only the next contract can.

Each agreement gets one suggestion from a closed list: pay_for_live_weeks, pay_per_unit, invest,
keep or not_enough_data, with what the fee would have been had the brand paid per unit sold at
the promotional price, never more than today's fee.

It does not know what the retailer pays for the goods, so it says nothing about the retailer's
profit. Supporting evidence only: it changes no finding, amount or route, and calls no model.
Every amount is worked out with Decimal.
"""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from contract.block import Block, BlockContext, BlockResult

Mechanic = Literal["display", "shelf_placement", "price_cut"]
Suggestion = Literal[
    "pay_per_unit", "pay_for_live_weeks", "invest", "keep", "not_enough_data"
]
EvidenceSource = Literal["deductions", "visits", "stores", "agreements"]

CENT = Decimal("0.01")
ZERO = Decimal("0.00")
HUNDRED = Decimal(100)
COMPLIANCE = "kpi.agreement_month_compliance"
PRODUCTS = "clean.products"
TABLE = "kpi.promo_pass_through"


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


class StorePassThrough(BaseModel):
    store_id: str
    live_weeks_pct: float
    promo_units: float
    discount_amount: float


class PassThrough(BaseModel):
    agreement_id: str
    retailer_id: str
    months: int
    fee_paid: float
    discount_amount: float
    pass_through_pct: float | None
    not_passed_on_amount: float
    disputable_months: int
    gap_beyond_disputes_amount: float
    live_weeks_pct: float
    promo_units: float
    fee_per_promo_unit: float | None
    discount_per_promo_unit_amount: float | None
    fee_if_paid_per_unit: float
    coverage_pct: float
    suggestion: Suggestion
    why: str
    stores: list[StorePassThrough]
    evidence: list[Evidence]


class EstimatePromoPassThroughInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    agreements: list[EffectiveTerms]
    tables: dict[str, int] = Field(default_factory=dict)


class EstimatePromoPassThroughOutput(BaseModel):
    estimates: list[PassThrough]
    fee_total: float = 0.0
    discount_total: float = 0.0
    reached_shoppers_total: float = 0.0
    not_passed_on_total: float = 0.0
    gap_beyond_disputes_total: float = 0.0
    suggestions: dict[str, int] = Field(default_factory=dict)
    summary: str = ""


class EstimatePromoPassThroughSettings(BaseModel):
    mechanics: list[str] = Field(default_factory=lambda: ["price_cut"])
    min_regular_weeks: int = 4
    min_discount_pct: float = 1.0
    min_coverage_pct: float = 50.0
    full_pass_through_pct: float = 100.0
    invest_min_pct: float = 150.0
    brand_share_pct: float = 100.0


def money(value: Decimal) -> Decimal:
    return value.quantize(CENT)


def dec(value: Any) -> Decimal:
    """A number from the store as Decimal; None is zero."""
    return ZERO if value is None else Decimal(str(value))


def pct_of(part: Decimal, whole: Decimal) -> float | None:
    return float((part / whole * HUNDRED).quantize(Decimal("0.1"))) if whole else None


def inr(value: Decimal) -> str:
    return f"INR {value:,.0f}"


def sql_text(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def by_store_month(
    agreements: list[EffectiveTerms],
    as_of: dt.date,
    with_list_price: bool,
    s: EstimatePromoPassThroughSettings,
) -> str:
    """Per agreement, month and store: the store-product weeks, how many had a known regular price,
    in how many the discount was live, the units sold at it and the discount given."""
    terms = ", ".join(
        f"({sql_text(a.agreement_id)}, DATE '{a.start.isoformat()}', "
        f"DATE '{a.end.isoformat()}')"
        for a in agreements
    )
    stores = ", ".join(
        f"({sql_text(a.agreement_id)}, {sql_text(x)})"
        for a in agreements
        for x in sorted(set(a.stores))
    )
    products = ", ".join(
        f"({sql_text(a.agreement_id)}, {sql_text(x)})"
        for a in agreements
        for x in sorted(set(a.products))
    )
    listed = (
        f"SELECT product_id, list_price FROM {PRODUCTS}"
        if with_list_price
        else "SELECT CAST(NULL AS VARCHAR) AS product_id, CAST(NULL AS DOUBLE) AS "
        "list_price WHERE FALSE"
    )
    live = (
        f"d.regular > 0 AND d.price <= d.regular * (1 - {s.min_discount_pct} / 100.0)"
    )
    return f"""
    WITH terms(agreement_id, start_date, end_date) AS (VALUES {terms}),
    in_stores(agreement_id, store_id) AS (VALUES {stores}),
    of_products(agreement_id, product_id) AS (VALUES {products}),
    listed AS ({listed}),
    sales AS (
        SELECT week, store_id, product_id, units, price
        FROM clean.sales_weekly WHERE week <= DATE '{as_of.isoformat()}'
    ),
    promoted AS (
        SELECT t.agreement_id, w.week, w.store_id, w.product_id, w.units, w.price
        FROM sales w
        JOIN in_stores i USING (store_id)
        JOIN of_products p ON p.product_id = w.product_id
                          AND p.agreement_id = i.agreement_id
        JOIN terms t ON t.agreement_id = i.agreement_id
                    AND w.week BETWEEN t.start_date AND t.end_date
    ),
    usual AS (
        SELECT store_id, product_id, COUNT(*) AS n, MEDIAN(price) AS price
        FROM sales
        WHERE (week, store_id, product_id) NOT IN
              (SELECT (week, store_id, product_id) FROM promoted)
        GROUP BY 1, 2
    ),
    d AS (
        SELECT p.*, CASE WHEN u.n >= {s.min_regular_weeks} THEN u.price
                         ELSE l.list_price END AS regular
        FROM promoted p
        LEFT JOIN usual u USING (store_id, product_id)
        LEFT JOIN listed l USING (product_id)
    )
    SELECT d.agreement_id, strftime(d.week, '%Y-%m') AS month, d.store_id,
           COUNT(*) AS weeks,
           COUNT(*) FILTER (WHERE d.regular > 0) AS weeks_known,
           COUNT(*) FILTER (WHERE {live}) AS weeks_live,
           COALESCE(SUM(d.units) FILTER (WHERE {live}), 0) AS units,
           COALESCE(SUM(CAST(d.units AS DECIMAL(18, 3))
                        * (CAST(d.regular AS DECIMAL(18, 4)) - CAST(d.price AS DECIMAL(18, 4))))
                    FILTER (WHERE {live}), 0) AS discount
    FROM d GROUP BY 1, 2, 3
    """


class EstimatePromoPassThrough(
    Block[EstimatePromoPassThroughInput, EstimatePromoPassThroughOutput]
):
    name = "estimate_promo_pass_through"
    input_model = EstimatePromoPassThroughInput
    output_model = EstimatePromoPassThroughOutput
    settings_model = EstimatePromoPassThroughSettings

    def run(
        self, inputs: EstimatePromoPassThroughInput, ctx: BlockContext
    ) -> BlockResult[EstimatePromoPassThroughOutput]:
        s = EstimatePromoPassThroughSettings.model_validate(ctx.settings)
        as_of = dt.date.fromisoformat(
            str((ctx.store.meta or {}).get("as_of_date") or dt.date.today())
        )
        paid_for = sorted(
            (a for a in inputs.agreements if a.mechanic in s.mechanics),
            key=lambda a: a.agreement_id,
        )
        usable = [a for a in paid_for if a.stores and a.products]
        tables = set(ctx.store.tables())
        cells: dict[str, list[dict[str, Any]]] = defaultdict(list)
        if usable:
            for row in ctx.store.query(
                by_store_month(usable, as_of, PRODUCTS in tables, s)
            ):
                cells[row["agreement_id"]].append(row)

        # Months below the threshold: the whole deduction can already be disputed there
        disputable: dict[str, set[str]] = defaultdict(set)
        if COMPLIANCE in tables:
            for row in ctx.store.query(
                f"SELECT agreement_id, month, compliance_rate, threshold_pct "
                f"FROM {COMPLIANCE} WHERE enough_visits"
            ):
                rate = dec(row["compliance_rate"]) * HUNDRED
                if rate.quantize(Decimal("0.0001")) < dec(row["threshold_pct"]):
                    disputable[row["agreement_id"]].add(row["month"])
        else:
            ctx.note(f"{COMPLIANCE} not found: no month is counted as disputable")

        estimates = [
            self._estimate(a, cells[a.agreement_id], disputable[a.agreement_id], s)
            for a in paid_for
        ]
        for e in estimates:
            ctx.decide(e.agreement_id, e.suggestion, e.why)
        if estimates:
            ctx.store.write(
                TABLE, [e.model_dump(exclude={"stores", "evidence"}) for e in estimates]
            )

        known = [e for e in estimates if e.suggestion != "not_enough_data"]

        def total(field: str) -> Decimal:
            return sum((dec(getattr(e, field)) for e in known), ZERO)

        fees, gap = total("fee_paid"), total("not_passed_on_amount")
        counts: dict[str, int] = defaultdict(int)
        for e in estimates:
            counts[e.suggestion] += 1
        short = sum(1 for e in known if e.not_passed_on_amount > 0)
        summary = (
            f"{len(known)} price-cut agreements: {inr(fees)} of fees, {inr(gap)} not passed "
            f"on to shoppers by {short} of them; "
            + ", ".join(f"{n} {k}" for k, n in sorted(counts.items()))
        )
        ctx.note(summary)
        return ctx.result(
            EstimatePromoPassThroughOutput(
                estimates=estimates,
                fee_total=float(money(fees)),
                discount_total=float(money(total("discount_amount"))),
                reached_shoppers_total=float(money(fees - gap)),
                not_passed_on_total=float(money(gap)),
                gap_beyond_disputes_total=float(
                    money(total("gap_beyond_disputes_amount"))
                ),
                suggestions=dict(counts),
                summary=summary,
            )
        )

    @staticmethod
    def _estimate(
        a: EffectiveTerms,
        rows: list[dict[str, Any]],
        disputable: set[str],
        s: EstimatePromoPassThroughSettings,
    ) -> PassThrough:
        months = {r["month"] for r in rows}
        monthly = dec(a.monthly_fee)
        fee = money(monthly * len(months))
        weeks = sum(int(r["weeks"]) for r in rows)
        known = sum(int(r["weeks_known"]) for r in rows)
        live = sum(int(r["weeks_live"]) for r in rows)
        units = sum((dec(r["units"]) for r in rows), ZERO)
        discount = money(sum((dec(r["discount"]) for r in rows), ZERO))
        gap = max(fee - discount, ZERO)
        failed = months & disputable
        kept_fee = money(monthly * len(months - failed))
        kept_discount = money(
            sum((dec(r["discount"]) for r in rows if r["month"] not in failed), ZERO)
        )
        # Never more than the whole gap: a month that gave more than its fee makes up for another
        beyond = min(gap, max(kept_fee - kept_discount, ZERO))
        through = pct_of(discount, fee)
        live_pct = pct_of(Decimal(live), Decimal(known)) or 0.0
        cover = pct_of(Decimal(known), Decimal(weeks)) or 0.0
        per_unit = min(fee, money(discount * dec(s.brand_share_pct) / HUNDRED))

        suggestion: Suggestion
        if not rows or cover < s.min_coverage_pct or through is None:
            suggestion = "not_enough_data"
            why = (
                "No sales of its products in its stores while it ran."
                if not rows
                else "There is no fee to compare with."
                if cover >= s.min_coverage_pct
                else f"The regular price is known for only {cover:.0f}% of its weeks."
            )
        elif through < s.full_pass_through_pct:
            said = (
                f"Shoppers got {inr(discount)} of discount for {inr(fee)} of fees "
                f"({through:.0f}%); the price was live in {live_pct:.0f}% of the weeks."
            )
            # Would paying only for the weeks the price was live have closed the gap?
            for_live = fee * Decimal(str(live_pct)) / HUNDRED
            if for_live <= discount:
                suggestion = "pay_for_live_weeks"
                why = f"{said} Paying only for those weeks would have closed the gap."
            else:
                suggestion = "pay_per_unit"
                why = f"{said} Even in the live weeks the discount was worth less than the fee."
        elif through >= s.invest_min_pct:
            suggestion = "invest"
            why = (
                f"Shoppers got {inr(discount)} of discount for {inr(fee)} of fees "
                f"({through:.0f}%): the retailer added to what the brand paid."
            )
        else:
            suggestion = "keep"
            why = (
                f"Shoppers got {inr(discount)} of discount for {inr(fee)} of fees "
                f"({through:.0f}%): the fee was passed on."
            )

        by_store: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for r in rows:
            by_store[r["store_id"]].append(r)
        lines = [
            StorePassThrough(
                store_id=store,
                live_weeks_pct=pct_of(
                    Decimal(sum(int(r["weeks_live"]) for r in some)),
                    Decimal(sum(int(r["weeks_known"]) for r in some)),
                )
                or 0.0,
                promo_units=float(sum((dec(r["units"]) for r in some), ZERO)),
                discount_amount=float(
                    money(sum((dec(r["discount"]) for r in some), ZERO))
                ),
            )
            for store, some in sorted(by_store.items())
        ]
        lines.sort(key=lambda x: (x.discount_amount, x.store_id))
        files = [a.source_file.get(t) for t in ("monthly_fee", "start", "end")]
        cited = list(dict.fromkeys(f for f in files if f)) or [a.agreement_id]
        return PassThrough(
            agreement_id=a.agreement_id,
            retailer_id=a.retailer_id,
            months=len(months),
            fee_paid=float(fee),
            discount_amount=float(discount),
            pass_through_pct=through,
            not_passed_on_amount=float(gap),
            disputable_months=len(failed),
            gap_beyond_disputes_amount=float(beyond),
            live_weeks_pct=live_pct,
            promo_units=float(units),
            fee_per_promo_unit=float(money(fee / units)) if units else None,
            discount_per_promo_unit_amount=float(money(discount / units))
            if units
            else None,
            fee_if_paid_per_unit=float(per_unit),
            coverage_pct=cover,
            suggestion=suggestion,
            why=why,
            stores=lines,
            evidence=[Evidence(source="agreements", id=f) for f in cited],
        )
