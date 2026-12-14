from __future__ import annotations

import datetime as dt
from typing import Any

from contract.block import make_context
from contract.store import Store

from .block import (
    ProposePromoReorder,
    ProposePromoReorderInput,
    ProposePromoReorderOutput,
)

MARCH = [dt.date(2026, 3, 2) + dt.timedelta(weeks=i) for i in range(5)]


def sales(
    store: str, product: str = "P1", units: int = 10, price: float = 10.0
) -> list[dict[str, Any]]:
    return [
        {
            "week": w,
            "store_id": store,
            "product_id": product,
            "units": units,
            "price": price,
        }
        for w in MARCH
    ]


def agreement(stores: list[str], products: list[str] | None = None) -> dict[str, Any]:
    return {
        "agreement_id": "A001",
        "retailer_id": "R01",
        "mechanic": "display",
        "start": dt.date(2026, 3, 1),
        "end": dt.date(2026, 3, 31),
        "stores": stores,
        "products": products or ["P1"],
    }


def estimate(rec: str = "extend") -> dict[str, Any]:
    return {
        "agreement_id": "A001",
        "recommendation": rec,
        "roi_pct": 150.0,
        "evidence": [{"source": "agreements", "id": "A001_amend_1"}],
    }


def run(
    rows: list[dict[str, Any]],
    stores: list[str],
    *,
    rec: str = "extend",
    visits: list[dict[str, Any]] | None = None,
    products: list[str] | None = None,
    **settings: Any,
) -> tuple[ProposePromoReorderOutput, Store]:
    store = Store()
    store.meta = {"as_of_date": "2026-04-10"}
    store.write("clean.sales_weekly", rows)
    if visits is not None:
        store.write("clean.visits", visits)
    inputs = ProposePromoReorderInput.model_validate(
        {"agreements": [agreement(stores, products)], "estimates": [estimate(rec)]}
    )
    out = ProposePromoReorder().run(
        inputs, make_context(store=store, settings=settings)
    )
    return out.output, store


def test_the_run_rate_is_projected_over_the_extension_and_lead_time() -> None:
    out, store = run(sales("S1") + sales("S2"), ["S1", "S2"])
    p = out.proposals[0]
    # 20 units a week; 3 months = 13 weeks + 2 lead = 15 weeks; +15% = 17.25 x 20 = 345
    assert p.weekly_units == 20.0 and p.cover_weeks == 15.0
    assert p.reorder_units == 345 and p.value == 3450.0
    assert p.lines[0].product_id == "P1" and p.lines[0].unit_price == 10.0
    assert out.reorder_units_total == 345 and out.value_total == 3450.0
    assert store.query("SELECT agreement_id, reorder_units FROM kpi.promo_reorder") == [
        {"agreement_id": "A001", "reorder_units": 345}
    ]


def test_only_promotions_proposed_for_extension_get_a_reorder() -> None:
    for rec in ("keep", "renegotiate", "fix_execution", "not_enough_data"):
        out, _ = run(sales("S1"), ["S1"], rec=rec)
        assert out.proposals == [] and out.reorder_units_total == 0


def test_quantities_round_up_to_whole_cases() -> None:
    out, _ = run(sales("S1"), ["S1"], case_size=24)
    # 10 x 17.25 = 172.5 -> 8 cases of 24
    assert out.proposals[0].reorder_units == 192


def test_only_the_last_weeks_set_the_run_rate() -> None:
    rows = sales("S1", units=2)[:1] + sales("S1", units=10)[1:]
    out, _ = run(rows, ["S1"], run_rate_weeks=4)
    assert out.proposals[0].weekly_units == 10.0


def test_a_recent_out_of_stock_marks_the_store_urgent_and_is_cited() -> None:
    visits = [
        {
            "visit_id": "V00001",
            "store_id": "S1",
            "date": dt.date(2026, 4, 2),
            "out_of_stock": True,
        },
        {
            "visit_id": "V00002",
            "store_id": "S2",
            "date": dt.date(2026, 4, 2),
            "out_of_stock": False,
        },
        {
            "visit_id": "V00003",
            "store_id": "S2",
            "date": dt.date(2026, 1, 2),
            "out_of_stock": True,
        },
    ]
    out, _ = run(sales("S1") + sales("S2"), ["S1", "S2"], visits=visits)
    p = out.proposals[0]
    assert p.urgent_stores == ["S1"] and out.urgent_total == 1
    assert [(e.source, e.id) for e in p.evidence] == [
        ("agreements", "A001_amend_1"),
        ("visits", "V00001"),
    ]


def test_it_runs_without_visits_and_with_no_sales() -> None:
    out, _ = run(sales("S1"), ["S1"])
    assert out.proposals[0].urgent_stores == []
    out, _ = run(sales("S9"), ["S1"])
    assert out.proposals == [] and out.value_total == 0.0
