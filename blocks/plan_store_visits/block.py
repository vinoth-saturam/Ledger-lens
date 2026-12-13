"""plan_store_visits: which stores to visit next month so that future deductions can be checked.

A deduction is held for the analyst as "insufficient evidence" when fewer than half of the
agreement's stores were visited in its month. Visiting the missing stores afterwards cannot change a
closed month, so this block looks forward: for each agreement whose recent months had too few
visits, it works out how many more stores must be visited each month to reach half, picks the stores
in scope that were visited least (none, usually), and groups them by cluster so one trip covers
several. Beside each plan it shows what that agreement's cases have cost so far (deductions held for
too few visits) and the monthly fee that cannot be checked while coverage stays thin.

It reads the compliance tables and the held findings. It changes no finding, amount or route, calls
no model, and works every amount out with ``Decimal``. The held amount is money that is already
held, not money that visiting would recover; the fee exposed is an upper bound, not a forecast.
"""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from contract.block import Block, BlockContext, BlockResult

FindingValue = Literal[
    "valid", "invalid", "partial", "no_agreement", "insufficient_evidence"
]
EvidenceSource = Literal["deductions", "visits", "stores", "agreements"]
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
    agreement_ids: list[str]
    finding: FindingValue


class EffectiveTerms(BaseModel):
    """The fields of EffectiveTerms this block reads; others are ignored."""

    agreement_id: str
    retailer_id: str
    start: dt.date
    end: dt.date
    stores: list[str]
    monthly_fee: float


class StoreVisit(BaseModel):
    store_id: str
    cluster: str
    region: str
    visits_in_window: int


class VisitPlan(BaseModel):
    agreement_id: str
    retailer_id: str
    stores_in_scope: int
    thin_months: list[str]
    average_visited: float
    visits_needed: int
    held_cases: int
    held_amount: float
    fee_exposed_per_month: float
    stores: list[StoreVisit]
    why: str
    evidence: list[Evidence]


class ClusterNeed(BaseModel):
    cluster: str
    region: str
    stores: int
    agreements: int
    fee_exposed_per_month: float


class PlanStoreVisitsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    records: list[DeductionRecord]
    agreements: list[EffectiveTerms]
    tables: dict[str, int] = {}


class PlanStoreVisitsOutput(BaseModel):
    plans: list[VisitPlan]
    clusters: list[ClusterNeed]
    stores_to_visit: int = 0
    held_amount_total: float = 0.0
    fee_exposed_total: float = 0.0
    months_checked: list[str] = []
    summary: str = ""


class PlanStoreVisitsSettings(BaseModel):
    window_months: int = 3
    min_thin_months: int = 1
    max_stores_per_agreement: int = 10
    max_evidence: int = 5


def money(value: Decimal) -> Decimal:
    return value.quantize(CENT, ROUND_HALF_UP)


def month_number(month: str) -> int:
    year, number = month.split("-")
    return int(year) * 12 + int(number) - 1


class PlanStoreVisits(Block[PlanStoreVisitsInput, PlanStoreVisitsOutput]):
    name = "plan_store_visits"
    input_model = PlanStoreVisitsInput
    output_model = PlanStoreVisitsOutput
    settings_model = PlanStoreVisitsSettings

    def run(
        self, inputs: PlanStoreVisitsInput, ctx: BlockContext
    ) -> BlockResult[PlanStoreVisitsOutput]:
        s = PlanStoreVisitsSettings.model_validate(ctx.settings)
        have = ctx.store.tables()
        if "kpi.agreement_month_compliance" not in have:
            return self._nothing(ctx, "no compliance figures to plan from")
        rows = ctx.store.query(
            "SELECT agreement_id, month, stores_in_scope, stores_visited, enough_visits "
            "FROM kpi.agreement_month_compliance"
        )
        months = sorted({str(r["month"]) for r in rows}, key=month_number)
        window = months[-s.window_months :] if months else []
        terms = {t.agreement_id: t for t in inputs.agreements}
        by_agreement: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for r in rows:
            if str(r["month"]) in window and str(r["agreement_id"]) in terms:
                by_agreement[str(r["agreement_id"])].append(r)

        visits: dict[tuple[str, str], int] = defaultdict(int)
        if "kpi.store_month_compliance" in have:
            for r in ctx.store.query(
                "SELECT agreement_id, month, store_id, visits FROM kpi.store_month_compliance"
            ):
                if str(r["month"]) in window:
                    visits[(str(r["agreement_id"]), str(r["store_id"]))] += int(
                        r["visits"]
                    )
        places: dict[str, dict[str, Any]] = {}
        if "clean.stores" in have:
            places = {
                str(r["store_id"]): r
                for r in ctx.store.query(
                    "SELECT store_id, region, cluster FROM clean.stores"
                )
            }
        amount = {
            str(r["deduction_id"]): Decimal(str(r["amount"]))
            for r in ctx.store.query(
                "SELECT deduction_id, amount FROM clean.deductions"
            )
        }
        held: dict[str, list[tuple[str, Decimal]]] = defaultdict(list)
        for rec in inputs.records:
            if rec.finding != "insufficient_evidence" or rec.month not in window:
                continue
            share = amount.get(rec.deduction_id, ZERO) / Decimal(
                max(len(rec.agreement_ids), 1)
            )
            for a in rec.agreement_ids:
                held[a].append((rec.deduction_id, share))

        plans: list[VisitPlan] = []
        for aid in sorted(by_agreement):
            t = terms[aid]
            months_of = by_agreement[aid]
            thin = sorted(
                (str(r["month"]) for r in months_of if not r["enough_visits"]),
                key=month_number,
            )
            if len(thin) < s.min_thin_months:
                continue
            scope = int(months_of[0]["stores_in_scope"])
            needed = max(
                -(-int(r["stores_in_scope"]) // 2) - int(r["stores_visited"])
                for r in months_of
                if not r["enough_visits"]
            )
            average = sum(int(r["stores_visited"]) for r in months_of) / len(months_of)
            ranked = sorted(
                set(t.stores), key=lambda st: (visits.get((aid, st), 0), st)
            )
            picked = [
                StoreVisit(
                    store_id=st,
                    cluster=str(places.get(st, {}).get("cluster", "")),
                    region=str(places.get(st, {}).get("region", "")),
                    visits_in_window=visits.get((aid, st), 0),
                )
                for st in ranked[: min(needed, s.max_stores_per_agreement)]
            ]
            cases = sorted(held.get(aid, []))
            held_amount = sum((a for _, a in cases), ZERO)
            fee = Decimal(str(t.monthly_fee))
            why = (
                f"{len(thin)} of the last {len(months_of)} month(s) had fewer than half of "
                f"its {scope} stores visited (about {average:.1f} a month). Visit "
                f"{needed} more store(s) a month to reach half"
            )
            why += (
                f"; {len(cases)} deduction(s) worth {money(held_amount)} were held for it."
                if cases
                else "."
            )
            plans.append(
                VisitPlan(
                    agreement_id=aid,
                    retailer_id=t.retailer_id,
                    stores_in_scope=scope,
                    thin_months=thin,
                    average_visited=round(average, 2),
                    visits_needed=needed,
                    held_cases=len(cases),
                    held_amount=float(money(held_amount)),
                    fee_exposed_per_month=float(money(fee)),
                    stores=picked,
                    why=why,
                    evidence=[
                        Evidence(source="agreements", id=aid),
                        *[
                            Evidence(source="deductions", id=d)
                            for d, _ in cases[: s.max_evidence]
                        ],
                        *[
                            Evidence(source="stores", id=p.store_id)
                            for p in picked[: s.max_evidence]
                        ],
                    ],
                )
            )
        plans.sort(
            key=lambda p: (-p.held_amount - p.fee_exposed_per_month, p.agreement_id)
        )
        clusters: dict[tuple[str, str], dict[str, Any]] = {}
        for p in plans:
            for st in p.stores:
                c = clusters.setdefault(
                    (st.cluster, st.region),
                    {"stores": set(), "agreements": set(), "fee": {}},
                )
                c["stores"].add(st.store_id)
                c["agreements"].add(p.agreement_id)
                c["fee"][p.agreement_id] = Decimal(str(p.fee_exposed_per_month))
        need = sorted(
            (
                ClusterNeed(
                    cluster=cl,
                    region=rg,
                    stores=len(c["stores"]),
                    agreements=len(c["agreements"]),
                    fee_exposed_per_month=float(money(sum(c["fee"].values(), ZERO))),
                )
                for (cl, rg), c in clusters.items()
            ),
            key=lambda c: (-c.fee_exposed_per_month, c.cluster),
        )
        held_total = sum((Decimal(str(p.held_amount)) for p in plans), ZERO)
        fee_total = sum((Decimal(str(p.fee_exposed_per_month)) for p in plans), ZERO)
        stores_total = len({st.store_id for p in plans for st in p.stores})
        if plans:  # a table cannot be built from no rows
            ctx.store.write(
                "kpi.store_visit_plan",
                [
                    {
                        "agreement_id": p.agreement_id,
                        "retailer_id": p.retailer_id,
                        "stores_in_scope": p.stores_in_scope,
                        "visits_needed": p.visits_needed,
                        "held_cases": p.held_cases,
                        "held_amount": p.held_amount,
                        "fee_exposed_per_month": p.fee_exposed_per_month,
                    }
                    for p in plans
                ],
            )
        summary = (
            f"{len(plans)} agreements need more visits ({stores_total} stores in "
            f"{len(need)} clusters); {money(fee_total)} of monthly fees cannot be checked "
            f"while coverage stays thin"
            if plans
            else "every agreement had enough visits in the recent months"
        )
        ctx.note(summary)
        return ctx.result(
            PlanStoreVisitsOutput(
                plans=plans,
                clusters=need,
                stores_to_visit=stores_total,
                held_amount_total=float(money(held_total)),
                fee_exposed_total=float(money(fee_total)),
                months_checked=window,
                summary=summary,
            )
        )

    @staticmethod
    def _nothing(ctx: BlockContext, why: str) -> BlockResult[PlanStoreVisitsOutput]:
        ctx.note(why)
        return ctx.result(PlanStoreVisitsOutput(plans=[], clusters=[], summary=why))
