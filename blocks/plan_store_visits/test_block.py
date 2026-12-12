from __future__ import annotations

import datetime as dt
from typing import Any

from contract.block import BlockContext, BlockResult, make_context
from contract.store import Store

from .block import PlanStoreVisits, PlanStoreVisitsInput, PlanStoreVisitsOutput

D = dt.date
STORES = [f"S{i:03d}" for i in range(1, 7)]


def terms(aid: str = "A001", **kw: Any) -> dict[str, Any]:
    return {
        "agreement_id": aid,
        "retailer_id": "R01",
        "start": D(2026, 1, 1),
        "end": D(2026, 6, 30),
        "stores": STORES,
        "monthly_fee": 100000.0,
    } | kw


def record(
    did: str,
    month: str,
    finding: str = "insufficient_evidence",
    ids: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "deduction_id": did,
        "retailer_id": "R01",
        "month": month,
        "agreement_ids": ids or ["A001"],
        "finding": finding,
    }


def month_row(aid: str, month: str, visited: int, scope: int = 6) -> dict[str, Any]:
    return {
        "agreement_id": aid,
        "month": month,
        "stores_in_scope": scope,
        "stores_visited": visited,
        "enough_visits": visited * 2 >= scope,
    }


def build(
    months: list[dict[str, Any]],
    deductions: dict[str, float] | None = None,
    visits: list[tuple[str, str, str, int]] | None = None,
    stores: bool = True,
) -> Store:
    store = Store()
    store.write("kpi.agreement_month_compliance", months)
    store.write(
        "kpi.store_month_compliance",
        [
            {"agreement_id": a, "month": m, "store_id": s, "visits": v}
            for a, m, s, v in (visits or [("A001", "2026-05", "S001", 1)])
        ],
    )
    if stores:
        store.write(
            "clean.stores",
            [
                {
                    "store_id": s,
                    "retailer_id": "R01",
                    "region": "North" if i < 3 else "South",
                    "cluster": "C1" if i < 3 else "C2",
                }
                for i, s in enumerate(STORES)
            ],
        )
    store.write(
        "clean.deductions",
        [
            {"deduction_id": d, "amount": a, "period_start": D(2026, 5, 1)}
            for d, a in (deductions or {"D1": 60000.0}).items()
        ],
    )
    return store


def run(
    store: Store,
    records: list[dict[str, Any]],
    agreements: list[dict[str, Any]] | None = None,
    **settings: Any,
) -> tuple[BlockResult[PlanStoreVisitsOutput], BlockContext]:
    ctx = make_context(store=store, settings=settings)
    return PlanStoreVisits().run(
        PlanStoreVisitsInput(records=records, agreements=agreements or [terms()]), ctx
    ), ctx


def test_an_agreement_with_too_few_visits_gets_a_plan_with_the_stores_to_visit() -> (
    None
):
    store = build([month_row("A001", "2026-05", visited=1)])
    result, _ = run(store, [record("D1", "2026-05")])
    [plan] = result.output.plans
    # Half of 6 stores is 3, one was visited: two more a month. S001 already had a visit, so it is last
    assert plan.visits_needed == 2 and plan.stores_in_scope == 6
    assert [s.store_id for s in plan.stores] == ["S002", "S003"]
    assert (plan.stores[0].cluster, plan.stores[0].region) == ("C1", "North")
    assert plan.held_cases == 1 and plan.held_amount == 60000.0
    assert plan.fee_exposed_per_month == 100000.0
    assert "Visit 2 more" in plan.why


def test_an_agreement_with_enough_visits_needs_no_plan() -> None:
    store = build([month_row("A001", "2026-05", visited=3)])
    result, ctx = run(store, [])
    assert result.output.plans == []
    assert "kpi.store_visit_plan" not in ctx.store.tables()
    assert "enough visits" in result.output.summary


def test_exactly_half_is_enough_and_one_short_is_not() -> None:
    enough, _ = run(build([month_row("A001", "2026-05", 3)]), [])
    short, _ = run(build([month_row("A001", "2026-05", 2)]), [])
    assert enough.output.plans == []
    assert short.output.plans[0].visits_needed == 1


def test_only_the_recent_months_count_and_only_held_cases_are_added_up() -> None:
    months = [
        month_row("A001", "2026-02", 0),
        month_row("A001", "2026-03", 3),
        month_row("A001", "2026-04", 3),
        month_row("A001", "2026-05", 2),
    ]
    store = build(months, {"D1": 50000.0, "D2": 70000.0, "D3": 90000.0, "D4": 10000.0})
    records = [
        record("D1", "2026-05"),
        record("D2", "2026-02"),  # before the three-month window
        record("D3", "2026-05", finding="invalid"),  # not held for visits
        record("D4", "2026-04"),
    ]
    result, _ = run(store, records)
    [plan] = result.output.plans
    assert result.output.months_checked == ["2026-03", "2026-04", "2026-05"]
    assert plan.thin_months == ["2026-05"]
    assert (plan.held_cases, plan.held_amount) == (2, 60000.0)


def test_a_deduction_covering_two_agreements_is_shared_between_them() -> None:
    months = [month_row("A001", "2026-05", 1), month_row("A002", "2026-05", 1)]
    store = build(months, {"D1": 80000.0})
    agreements = [terms("A001"), terms("A002", monthly_fee=50000.0)]
    result, _ = run(store, [record("D1", "2026-05", ids=["A001", "A002"])], agreements)
    amounts = {p.agreement_id: p.held_amount for p in result.output.plans}
    assert amounts == {"A001": 40000.0, "A002": 40000.0}
    assert result.output.held_amount_total == 80000.0
    assert result.output.fee_exposed_total == 150000.0


def test_clusters_group_the_stores_to_visit_by_the_money_exposed() -> None:
    months = [month_row("A001", "2026-05", 0), month_row("A002", "2026-05", 0)]
    agreements = [terms("A001"), terms("A002", monthly_fee=30000.0)]
    visits = [("A001", "2026-05", s, 0) for s in STORES] + [
        ("A002", "2026-05", s, 0) for s in STORES
    ]
    result, _ = run(build(months, visits=visits), [], agreements)
    assert (
        result.output.stores_to_visit == 3
    )  # S001-S003 named by both, all in cluster C1
    [first] = result.output.clusters
    assert (first.cluster, first.region) == ("C1", "North")
    assert first.stores == 3 and first.agreements == 2
    assert first.fee_exposed_per_month == 130000.0


def test_plans_are_ranked_by_held_amount_plus_fee_exposed() -> None:
    months = [month_row("A001", "2026-05", 1), month_row("A002", "2026-05", 1)]
    agreements = [
        terms("A001", monthly_fee=10000.0),
        terms("A002", monthly_fee=20000.0),
    ]
    store = build(months, {"D1": 50000.0})
    result, _ = run(store, [record("D1", "2026-05", ids=["A001"])], agreements)
    assert [p.agreement_id for p in result.output.plans] == ["A001", "A002"]


def test_a_plan_cites_the_agreement_the_held_deductions_and_the_stores() -> None:
    store = build([month_row("A001", "2026-05", 1)])
    result, _ = run(store, [record("D1", "2026-05")])
    cited = {(e.source, e.id) for e in result.output.plans[0].evidence}
    assert cited == {
        ("agreements", "A001"),
        ("deductions", "D1"),
        ("stores", "S002"),
        ("stores", "S003"),
    }


def test_max_stores_limits_the_stores_named() -> None:
    store = build([month_row("A001", "2026-05", 0)])
    result, _ = run(store, [], max_stores_per_agreement=1)
    assert len(result.output.plans[0].stores) == 1
    assert result.output.plans[0].visits_needed == 3


def test_it_works_without_the_compliance_figures_and_changes_nothing() -> None:
    result, _ = run(Store(), [record("D1", "2026-05")])
    assert result.output.plans == [] and "no compliance" in result.output.summary


def test_it_writes_its_table_when_there_is_a_plan() -> None:
    result, ctx = run(
        build([month_row("A001", "2026-05", 1)]), [record("D1", "2026-05")]
    )
    rows = ctx.store.query(
        "SELECT agreement_id, visits_needed, held_amount FROM kpi.store_visit_plan"
    )
    assert rows == [
        {"agreement_id": "A001", "visits_needed": 2, "held_amount": 60000.0}
    ]
