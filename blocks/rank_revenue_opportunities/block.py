"""rank_revenue_opportunities: one ranked list of what is worth acting on, and a headline for it.

The Revenue opportunities steps each find something: the expected recovery of open disputes
(``score_recovery``), the stores that need visiting (``plan_store_visits``), the retailers whose
deductions turned unusual (``detect_deduction_anomalies``) and the promotions to extend, renegotiate
or fix (``estimate_promo_roi``). This block puts them in one list. Every amount is worked out here with
``Decimal`` from those steps' figures. The amounts are of different kinds (expected recovery, per month,
at risk), so each row says which kind it is, they are never added together, and the list is ordered by
kind first - money that can be claimed now, then losses to stop, then money at risk, then upside - and by
the money at stake within each kind. A larger revenue estimate never outranks cash that can be recovered.

The headline is the only thing a model writes. When a model is available it is given the top rows
(already ranked, amounts already formatted) and asked for two or three sentences; the reply is
accepted only if every number in it appears in what it was given. Otherwise, or on any model error,
a template sentence built from the same rows is used. The model never ranks, never computes an amount
and never changes a row. Nothing here changes a finding, amount or route.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from contract.block import Block, BlockContext, BlockResult
from contract.model import ModelError

Kind = Literal["recover", "gain", "save", "risk"]
Confidence = Literal["high", "medium", "low"]
CENT = Decimal("0.01")
ZERO = Decimal("0.00")
KIND_ORDER = {"recover": 0, "save": 1, "risk": 2, "gain": 3}
# (source, name, kind of amount, what it means), in the order a director reads them
THEMES: list[tuple[str, str, str, str]] = [
    (
        "queue",
        "Open disputes held for the analyst",
        "recover",
        "Expected to be won; a person files each one.",
    ),
    (
        "fix",
        "Promotions that are not being run in the stores",
        "save",
        "Revenue missed each month where the promotion was paid for but not executed.",
    ),
    (
        "renegotiate",
        "Promotions that cost more than they earned",
        "save",
        "Fee above the extra margin, each month: lower the fee or change the mechanic.",
    ),
    (
        "visits",
        "Agreements with too few store visits",
        "risk",
        "Monthly fees that cannot be checked while visits stay thin.",
    ),
    (
        "anomaly",
        "Retailers whose deductions turned unusual",
        "risk",
        "Disputable amount in the months that jumped.",
    ),
    (
        "extend",
        "Promotions that paid back well",
        "gain",
        "Extra margin above the fee each month: propose extending them.",
    ),
]
KIND_WORDS: dict[str, str] = {
    "recover": "expected to be recovered",
    "gain": "more a month",
    "save": "a month saved",
    "risk": "at risk",
}


class Cite(BaseModel):
    source: str
    id: str
    quote: str | None = None


class CaseScore(BaseModel):
    """The fields of CaseScore this block reads; others are ignored."""

    deduction_id: str
    retailer_id: str
    reason: str
    route: str
    exception: str | None = None
    amount: float
    win_rate: float
    expected_amount: float
    basis: str
    why: str


class VisitPlan(BaseModel):
    """The fields of VisitPlan this block reads; others are ignored."""

    agreement_id: str
    retailer_id: str
    visits_needed: int
    fee_exposed_per_month: float
    stores: list[dict[str, Any]] = []
    why: str
    evidence: list[Cite] = []


class Anomaly(BaseModel):
    """The fields of Anomaly this block reads; others are ignored."""

    retailer_id: str
    month: str
    amount_at_stake: float
    confidence: Confidence
    why: str
    evidence: list[Cite] = []


class RoiEstimate(BaseModel):
    """The fields of RoiEstimate this block reads; others are ignored."""

    agreement_id: str
    retailer_id: str
    months: int
    fee_paid: float
    incremental_revenue: float
    incremental_margin: float
    missed_revenue: float
    recommendation: str
    confidence: Confidence
    why: str
    evidence: list[Cite] = []


class Opportunity(BaseModel):
    key: str
    kind: Kind
    action: str
    retailer_id: str
    worth: float
    how_sure: str
    source: str
    why: str
    detail: str
    evidence: list[Cite]


class Theme(BaseModel):
    theme: str
    kind: Kind
    count: int
    worth: float
    note: str


class Headline(BaseModel):
    text: str


class RankRevenueOpportunitiesInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scores: list[CaseScore] = []
    plans: list[VisitPlan] = []
    anomalies: list[Anomaly] = []
    estimates: list[RoiEstimate] = []


class RankRevenueOpportunitiesOutput(BaseModel):
    opportunities: list[Opportunity]
    headline: str = ""
    headline_by: Literal["model", "template"] = "template"
    totals: dict[str, float] = {}
    themes: list[Theme] = []
    portfolio: dict[str, float] = {}
    summary: str = ""


class RankRevenueOpportunitiesSettings(BaseModel):
    max_per_source: int = 8
    max_cited: int = 25
    headline_top: int = 5
    write_headline: bool = True
    max_headline_chars: int = 700


def money(value: Decimal) -> Decimal:
    return value.quantize(CENT, ROUND_HALF_UP)


def inr(value: Decimal | float) -> str:
    """₹ with Indian digit grouping (₹1,23,456), whole rupees."""
    n = int(Decimal(str(value)).quantize(Decimal("1"), ROUND_HALF_UP))
    digits = str(abs(n))
    head, tail = digits[:-3], digits[-3:]
    groups = re.findall(r"\d{1,2}(?=(?:\d{2})*$)", head) if head else []
    return ("-" if n < 0 else "") + "₹" + ",".join([*groups, tail])


def words(value: str) -> str:
    return value.replace("_", " ")


NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")


def numbers_in(text: str) -> set[str]:
    return {m.group(0).replace(",", "").rstrip(".") for m in NUMBER.finditer(text)}


def headline_is_grounded(text: str, given: str, limit: int) -> bool:
    """A reply is accepted only when it is short and every number in it was in what the model
    was given (amounts as given, counts, months, ids)."""
    stripped = text.strip()
    if not stripped or len(stripped) > limit:
        return False
    return numbers_in(stripped) <= numbers_in(given)


def template_headline(rows: list[Opportunity], top: int) -> str:
    if not rows:
        return "No opportunities were found in this run."
    parts = [f"{r.action}: {inr(r.worth)} {KIND_WORDS[r.kind]}" for r in rows[:top]]
    return (
        f"{len(rows)} opportunities, money to claim first. " + "; ".join(parts) + ". "
        "The amounts are different kinds of money and are not added together."
    )


class RankRevenueOpportunities(
    Block[RankRevenueOpportunitiesInput, RankRevenueOpportunitiesOutput]
):
    name = "rank_revenue_opportunities"
    input_model = RankRevenueOpportunitiesInput
    output_model = RankRevenueOpportunitiesOutput
    settings_model = RankRevenueOpportunitiesSettings

    def run(
        self, inputs: RankRevenueOpportunitiesInput, ctx: BlockContext
    ) -> BlockResult[RankRevenueOpportunitiesOutput]:
        s = RankRevenueOpportunitiesSettings.model_validate(ctx.settings)
        names: dict[str, str] = {}
        if "clean.retailers" in ctx.store.tables():
            names = {
                str(r["retailer_id"]): str(r["name"])
                for r in ctx.store.query(
                    "SELECT retailer_id, name FROM clean.retailers"
                )
            }

        def who(retailer_id: str) -> str:
            return names.get(retailer_id, retailer_id)

        # Every candidate first, by source; the list shows the biggest few of each, but the totals and
        # the summary by theme are over all of them
        found: dict[str, list[Opportunity]] = {
            k: []
            for k in ("queue", "extend", "renegotiate", "fix", "visits", "anomaly")
        }

        # 1. Open disputes held for the analyst, by retailer: expected recovery
        held: dict[str, list[CaseScore]] = defaultdict(list)
        for c in inputs.scores:
            if c.route == "analyst":
                held[c.retailer_id].append(c)
        for retailer, members in held.items():
            worth = sum((Decimal(str(c.expected_amount)) for c in members), ZERO)
            total = sum((Decimal(str(c.amount)) for c in members), ZERO)
            learned = any(c.basis != "prior" for c in members)
            ordered = sorted(
                members, key=lambda c: (-c.expected_amount, c.deduction_id)
            )
            found["queue"].append(
                Opportunity(
                    key=f"queue:{retailer}",
                    kind="recover",
                    action=f"Work the {len(members)} held "
                    f"dispute{'s' if len(members) != 1 else ''} of {who(retailer)}",
                    retailer_id=retailer,
                    worth=float(money(worth)),
                    how_sure="Learned from past outcomes"
                    if learned
                    else "Starting rate",
                    source="Score expected recovery",
                    why=f"{inr(total)} could be disputed; about {inr(worth)} is expected to be "
                    "won. A person files each one: they are over the filing limit or held for a check.",
                    detail=" ".join(dict.fromkeys(c.why for c in ordered[:3])),
                    evidence=[
                        Cite(
                            source="deductions",
                            id=c.deduction_id,
                            quote=f"{words(c.reason)}: {inr(c.amount)} disputable, "
                            f"{c.win_rate * 100:.0f}% to win, {inr(c.expected_amount)} expected"
                            + (f" (held: {words(c.exception)})" if c.exception else ""),
                        )
                        for c in ordered[: s.max_cited]
                    ],
                )
            )

        # 2. Promotions: extend, renegotiate, fix execution
        measured = [
            e for e in inputs.estimates if e.recommendation != "not_enough_data"
        ]
        for e in inputs.estimates:
            months = Decimal(max(e.months, 1))
            fee, margin = Decimal(str(e.fee_paid)), Decimal(str(e.incremental_margin))
            if e.recommendation == "extend":
                worth, kind, verb, src = (
                    (margin - fee) / months,
                    "gain",
                    "Extend",
                    "extend",
                )
            elif e.recommendation == "renegotiate":
                worth, kind, verb, src = (
                    (fee - margin) / months,
                    "save",
                    "Renegotiate",
                    "renegotiate",
                )
            elif e.recommendation == "fix_execution":
                worth = Decimal(str(e.missed_revenue)) / months
                kind, verb, src = "save", "Fix execution of", "fix"
            else:
                continue
            if worth <= 0:
                continue
            found[src].append(
                Opportunity(
                    key=f"roi:{e.agreement_id}",
                    kind=kind,
                    action=f"{verb} {e.agreement_id} ({who(e.retailer_id)})",
                    retailer_id=e.retailer_id,
                    worth=float(money(worth)),
                    how_sure=e.confidence.capitalize(),
                    source="Estimate promotion ROI",
                    why=e.why,
                    detail=f"{e.why} Over {e.months} month(s): incremental revenue "
                    f"{inr(e.incremental_revenue)}, extra margin {inr(margin)} against fees of "
                    f"{inr(fee)}.",
                    evidence=e.evidence,
                )
            )

        # 3. Store visits: fees that cannot be checked while visits stay thin
        for p in inputs.plans:
            clusters = sorted(
                {str(x.get("cluster")) for x in p.stores if x.get("cluster")}
            )
            found["visits"].append(
                Opportunity(
                    key=f"visits:{p.agreement_id}",
                    kind="risk",
                    action=f"Visit {p.visits_needed} more store"
                    f"{'s' if p.visits_needed != 1 else ''} a month for {p.agreement_id}"
                    + (f" ({', '.join(clusters)})" if clusters else ""),
                    retailer_id=p.retailer_id,
                    worth=float(money(Decimal(str(p.fee_exposed_per_month)))),
                    how_sure="Upper bound",
                    source="Plan store visits",
                    why=p.why,
                    detail=f"{p.why} The fee exposed is the most that cannot be checked while "
                    "coverage stays thin, not a forecast. A visit cannot change a month that has "
                    "closed; it makes next month's deductions checkable.",
                    evidence=[
                        Cite(
                            source=e.source,
                            id=e.id,
                            quote=(
                                f"{x.get('cluster', '')} · {x.get('region', '')} · "
                                f"{x.get('visits_in_window', 0)} visit(s) lately"
                                if e.source == "stores"
                                and (
                                    x := next(
                                        (
                                            y
                                            for y in p.stores
                                            if y.get("store_id") == e.id
                                        ),
                                        None,
                                    )
                                )
                                else e.quote
                            ),
                        )
                        for e in p.evidence
                    ],
                )
            )

        # 4. Retailers whose deductions turned unusual
        for a in inputs.anomalies:
            found["anomaly"].append(
                Opportunity(
                    key=f"anomaly:{a.retailer_id}|{a.month}",
                    kind="risk",
                    action=f"Talk to {who(a.retailer_id)} about {a.month}",
                    retailer_id=a.retailer_id,
                    worth=float(money(Decimal(str(a.amount_at_stake)))),
                    how_sure=a.confidence.capitalize(),
                    source="Flag unusual retailer deductions",
                    why=a.why,
                    detail=f"{a.why} A prompt to look at the retailer, not a finding about any "
                    "deduction.",
                    evidence=a.evidence,
                )
            )

        for bucket in found.values():
            bucket.sort(key=lambda r: (-r.worth, r.key))
        rows = [r for bucket in found.values() for r in bucket[: s.max_per_source]]
        rows.sort(key=lambda r: (KIND_ORDER[r.kind], -r.worth, r.key))

        def sum_of(items: list[Opportunity]) -> Decimal:
            return sum((Decimal(str(r.worth)) for r in items), ZERO)

        every = [r for bucket in found.values() for r in bucket]
        totals = {
            kind: float(money(sum_of([r for r in every if r.kind == kind])))
            for kind in KIND_WORDS
        }
        themes = [
            Theme(
                theme=name,
                kind=kind,
                count=len(found[key]),
                worth=float(money(sum_of(found[key]))),
                note=note,
            )
            for key, name, kind, note in THEMES
            if found[key]
        ]

        # The portfolio: the whole picture, not only the rows shown
        fees = sum((Decimal(str(e.fee_paid)) for e in measured), ZERO)
        gained = sum((Decimal(str(e.incremental_margin)) for e in measured), ZERO)
        open_cases = inputs.scores
        held_cases = [c for c in open_cases if c.route == "analyst"]
        portfolio = {
            "open_disputes": float(len(open_cases)),
            "open_amount": float(
                money(sum((Decimal(str(c.amount)) for c in open_cases), ZERO))
            ),
            "expected_all": float(
                money(sum((Decimal(str(c.expected_amount)) for c in open_cases), ZERO))
            ),
            "held_cases": float(len(held_cases)),
            "expected_held": float(
                money(sum((Decimal(str(c.expected_amount)) for c in held_cases), ZERO))
            ),
            "promotions_measured": float(len(measured)),
            "promo_fees_paid": float(money(fees)),
            "promo_extra_margin": float(money(gained)),
            "promo_return_pct": float(
                ((gained - fees) / fees * 100).quantize(CENT, ROUND_HALF_UP)
            )
            if fees
            else 0.0,
            "fees_below_breakeven": float(
                money(
                    sum(
                        (
                            Decimal(str(e.fee_paid))
                            for e in measured
                            if e.recommendation == "renegotiate"
                        ),
                        ZERO,
                    )
                )
            ),
            "missed_revenue": float(
                money(
                    sum(
                        (Decimal(str(e.missed_revenue)) for e in inputs.estimates), ZERO
                    )
                )
            ),
            "visit_fee_exposed": float(
                money(
                    sum(
                        (Decimal(str(p.fee_exposed_per_month)) for p in inputs.plans),
                        ZERO,
                    )
                )
            ),
        }

        headline, by = template_headline(rows, s.headline_top), "template"
        if s.write_headline and rows and ctx.model is not None:
            asked = json.dumps(
                {
                    "top": [
                        {
                            "action": r.action,
                            "kind": r.kind,
                            "worth_text": inr(r.worth),
                            "how_sure": r.how_sure,
                            "source": r.source,
                            "why": r.why,
                        }
                        for r in rows[: s.headline_top]
                    ],
                    "counts": {"opportunities": len(rows)},
                    "totals": {k: inr(v) for k, v in totals.items()},
                    "themes": [
                        {
                            "theme": x.theme,
                            "count": x.count,
                            "worth_text": inr(x.worth),
                            "kind": x.kind,
                        }
                        for x in themes
                    ],
                    "return_on_promotion_fees": f"{portfolio['promo_return_pct']:g}%",
                },
                ensure_ascii=False,
            )
            try:
                system = (
                    Path(__file__).with_name("prompt.md").read_text(encoding="utf-8")
                )
                reply = ctx.model.complete(
                    [
                        {"role": "system", "content": system},
                        {"role": "user", "content": asked},
                    ],
                    schema=Headline,
                    max_tokens=500,
                    purpose="revenue opportunities headline",
                )
                if headline_is_grounded(reply.parsed.text, asked, s.max_headline_chars):
                    headline, by = reply.parsed.text.strip(), "model"
                else:
                    ctx.note(
                        "the model's headline used a figure it was not given: the template is used"
                    )
            except ModelError as error:
                ctx.note(
                    f"the model could not write the headline ({error}): the template is used"
                )
        summary = (
            f"{len(rows)} opportunities ranked; headline written by the {by}"
            if rows
            else "no opportunities found"
        )
        ctx.note(summary)
        return ctx.result(
            RankRevenueOpportunitiesOutput(
                opportunities=rows,
                headline=headline,
                headline_by=by,
                totals=totals,
                themes=themes,
                portfolio=portfolio,
                summary=summary,
            )
        )
