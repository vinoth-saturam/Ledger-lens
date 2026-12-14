"""propose_promo_reorder: how much to reorder when a promotion is extended.

Reads the promotions that estimate_promo_roi proposed to extend. For each, the weekly
run rate of its store-product pairs over the last weeks the promotion ran is projected
over the extension plus the supplier lead time, with a safety margin, and rounded up to
whole cases. Stores whose rep reported an out-of-stock recently are named, so the order
can go to them first.

Supporting proposal only: this changes no finding, amount or route, and calls no model.
Quantities and values are worked out with Decimal.
"""

from __future__ import annotations

import datetime as dt
import math
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from contract.block import Block, BlockContext, BlockResult

Mechanic = Literal["display", "shelf_placement", "price_cut"]
EvidenceSource = Literal["deductions", "visits", "stores", "agreements"]

CENT = Decimal("0.01")
ZERO = Decimal("0.00")
HUNDRED = Decimal(100)
TABLE = "kpi.promo_reorder"
VISITS = "clean.visits"


class Evidence(BaseModel):
    source: EvidenceSource
    id: str
    quote: str | None = None


class EffectiveTerms(BaseModel):
    """The fields of EffectiveTerms the proposal reads; others are ignored."""

    agreement_id: str
    retailer_id: str
    mechanic: Mechanic
    start: dt.date
    end: dt.date
    stores: list[str]
    products: list[str]


class RoiEstimate(BaseModel):
    """The fields of RoiEstimate the proposal reads; others are ignored."""

    agreement_id: str
    recommendation: str
    roi_pct: float | None = None
    evidence: list[Evidence] = Field(default_factory=list)


class ReorderLine(BaseModel):
    product_id: str
    weekly_units: float
    reorder_units: int
    unit_price: float
    value: float


class ReorderProposal(BaseModel):
    agreement_id: str
    retailer_id: str
    mechanic: Mechanic
    stores: int
    cover_weeks: float
    weekly_units: float
    reorder_units: int
    value: float
    urgent_stores: list[str]
    lines: list[ReorderLine]
    why: str
    evidence: list[Evidence]


class ProposePromoReorderInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    agreements: list[EffectiveTerms]
    estimates: list[RoiEstimate] = Field(default_factory=list)


class ProposePromoReorderOutput(BaseModel):
    proposals: list[ReorderProposal]
    reorder_units_total: int = 0
    value_total: float = 0.0
    urgent_total: int = 0
    summary: str = ""


class ProposePromoReorderSettings(BaseModel):
    run_rate_weeks: int = 4
    extension_months: int = 3
    lead_time_weeks: float = 2.0
    safety_pct: float = 15.0
    case_size: int = 1
    urgent_lookback_days: int = 30
    max_evidence: int = 5


def money(value: Decimal) -> Decimal:
    return value.quantize(CENT)


def dec(value: Any) -> Decimal:
    return ZERO if value is None else Decimal(str(value))


def sql_list(values: list[str]) -> str:
    return ", ".join("'" + v.replace("'", "''") + "'" for v in sorted(set(values)))


def inr(value: Decimal) -> str:
    return f"INR {value:,.0f}"


class ProposePromoReorder(Block[ProposePromoReorderInput, ProposePromoReorderOutput]):
    name = "propose_promo_reorder"
    input_model = ProposePromoReorderInput
    output_model = ProposePromoReorderOutput
    settings_model = ProposePromoReorderSettings

    def run(
        self, inputs: ProposePromoReorderInput, ctx: BlockContext
    ) -> BlockResult[ProposePromoReorderOutput]:
        s = ProposePromoReorderSettings.model_validate(ctx.settings)
        as_of = dt.date.fromisoformat(
            str((ctx.store.meta or {}).get("as_of_date") or dt.date.today())
        )
        by_id = {a.agreement_id: a for a in inputs.agreements}
        extend = sorted(
            (e for e in inputs.estimates if e.recommendation == "extend"),
            key=lambda e: e.agreement_id,
        )
        have_visits = VISITS in ctx.store.tables()
        if not have_visits:
            ctx.note(f"{VISITS} not found: no store is marked urgent")

        proposals: list[ReorderProposal] = []
        for est in extend:
            terms = by_id.get(est.agreement_id)
            if terms is None:
                ctx.note(f"{est.agreement_id}: no terms given, skipped")
                continue
            proposal = self._propose(terms, est, ctx, s, as_of, have_visits)
            if proposal is None:
                continue
            ctx.decide(proposal.agreement_id, "reorder", proposal.why)
            proposals.append(proposal)

        if proposals:
            ctx.store.write(
                TABLE,
                [
                    {
                        "agreement_id": p.agreement_id,
                        "product_id": line.product_id,
                        "weekly_units": line.weekly_units,
                        "reorder_units": line.reorder_units,
                        "unit_price": line.unit_price,
                        "value": line.value,
                        "urgent": bool(p.urgent_stores),
                    }
                    for p in proposals
                    for line in p.lines
                ],
            )
        units = sum(p.reorder_units for p in proposals)
        value = sum((dec(p.value) for p in proposals), ZERO)
        urgent = sum(1 for p in proposals if p.urgent_stores)
        summary = (
            f"{len(proposals)} promotions to reorder for: {units:,} units worth "
            f"{inr(value)} with every promotion added up (promotions that share stores "
            f"and products overlap, so this is an upper bound); {urgent} with a store "
            "out of stock recently"
        )
        ctx.note(summary)
        return ctx.result(
            ProposePromoReorderOutput(
                proposals=proposals,
                reorder_units_total=units,
                value_total=float(money(value)),
                urgent_total=urgent,
                summary=summary,
            )
        )

    @staticmethod
    def _propose(
        a: EffectiveTerms,
        est: RoiEstimate,
        ctx: BlockContext,
        s: ProposePromoReorderSettings,
        as_of: dt.date,
        have_visits: bool,
    ) -> ReorderProposal | None:
        stores, products = sorted(set(a.stores)), sorted(set(a.products))
        if not stores or not products:
            return None
        last = min(a.end, as_of)
        rows = ctx.store.query(
            "SELECT store_id, product_id, week, units, price FROM clean.sales_weekly "
            f"WHERE store_id IN ({sql_list(stores)}) AND product_id IN ({sql_list(products)}) "
            f"AND week BETWEEN DATE '{a.start.isoformat()}' AND DATE '{last.isoformat()}' "
            "ORDER BY store_id, product_id, week DESC"
        )
        pairs: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        for r in rows:
            if len(pairs[(r["store_id"], r["product_id"])]) < s.run_rate_weeks:
                pairs[(r["store_id"], r["product_id"])].append(r)
        if not pairs:
            return None

        # Weekly units and price-weighted units per product, from each pair's last weeks
        units: dict[str, Decimal] = defaultdict(lambda: ZERO)
        worth: dict[str, Decimal] = defaultdict(lambda: ZERO)
        for (_, product), weeks in pairs.items():
            n = Decimal(len(weeks))
            rate = sum((dec(w["units"]) for w in weeks), ZERO) / n
            price = sum((dec(w["price"]) for w in weeks), ZERO) / n
            units[product] += rate
            worth[product] += rate * price

        cover = Decimal(s.extension_months) * Decimal(52) / Decimal(12) + Decimal(
            str(s.lead_time_weeks)
        )
        factor = cover * (Decimal(1) + Decimal(str(s.safety_pct)) / HUNDRED)
        case = max(s.case_size, 1)
        lines: list[ReorderLine] = []
        for product in sorted(units):
            if units[product] <= 0:
                continue
            need = units[product] * factor
            qty = int(math.ceil(float(need) / case)) * case
            price = (worth[product] / units[product]).quantize(CENT, ROUND_HALF_UP)
            lines.append(
                ReorderLine(
                    product_id=product,
                    weekly_units=float(units[product].quantize(Decimal("0.1"))),
                    reorder_units=qty,
                    unit_price=float(price),
                    value=float(money(price * qty)),
                )
            )
        if not lines:
            return None

        urgent: list[str] = []
        evidence = [e for e in est.evidence if e.source == "agreements"]
        if not evidence:
            evidence = [Evidence(source="agreements", id=a.agreement_id)]
        if have_visits:
            since = as_of - dt.timedelta(days=s.urgent_lookback_days)
            seen: set[str] = set()
            for v in ctx.store.query(
                "SELECT visit_id, store_id FROM clean.visits "
                f"WHERE store_id IN ({sql_list(stores)}) AND out_of_stock = TRUE "
                f"AND date BETWEEN DATE '{since.isoformat()}' AND DATE '{as_of.isoformat()}' "
                "ORDER BY date DESC, visit_id"
            ):
                if v["store_id"] not in seen:
                    seen.add(v["store_id"])
                    urgent.append(str(v["store_id"]))
                    if len(evidence) < s.max_evidence:
                        evidence.append(
                            Evidence(
                                source="visits",
                                id=str(v["visit_id"]),
                                quote=f"{v['store_id']} reported out of stock",
                            )
                        )
        urgent.sort()

        total_units = sum(line.reorder_units for line in lines)
        total_value = sum((dec(line.value) for line in lines), ZERO)
        weekly = sum((units[p] for p in units), ZERO)
        roi = (
            f"{est.roi_pct:.0f}% return on fee" if est.roi_pct is not None else "extend"
        )
        why = (
            f"Proposed for extension ({roi}). {weekly:,.0f} units a week across "
            f"{len(stores)} stores, for {cover:.1f} weeks with {s.safety_pct:g}% spare: "
            f"{total_units:,} units, about {inr(total_value)}."
            + (
                f" {len(urgent)} stores reported out of stock recently."
                if urgent
                else ""
            )
        )
        return ReorderProposal(
            agreement_id=a.agreement_id,
            retailer_id=a.retailer_id,
            mechanic=a.mechanic,
            stores=len(stores),
            cover_weeks=float(cover.quantize(Decimal("0.1"))),
            weekly_units=float(weekly.quantize(Decimal("0.1"))),
            reorder_units=total_units,
            value=float(money(total_value)),
            urgent_stores=urgent,
            lines=lines,
            why=why,
            evidence=evidence,
        )
