from __future__ import annotations

import datetime as dt
from typing import Any

import pytest

from contract.block import make_context
from contract.store import Store

from .block import EstimatePromoRoi, EstimatePromoRoiInput, EstimatePromoRoiOutput

# Eight quiet weeks in January and February, then the promotion's five Mondays in March
QUIET = [dt.date(2026, 1, 5) + dt.timedelta(weeks=i) for i in range(8)]
MARCH = [dt.date(2026, 3, 2) + dt.timedelta(weeks=i) for i in range(5)]


def sales(
    store: str,
    product: str = "P1",
    *,
    quiet: float = 10,
    promo: float = 15,
    price: float = 10.0,
    promo_price: float | None = None,
    quiet_weeks: list[dt.date] | None = None,
) -> list[dict[str, Any]]:
    """Quiet weeks wobble by one either side of `quiet` (eight of them average exactly
    `quiet`), so every baseline has some spread; promoted weeks sell exactly `promo`."""
    rows = []
    for i, week in enumerate(quiet_weeks if quiet_weeks is not None else QUIET):
        rows.append(
            {"week": week, "store_id": store, "product_id": product,
             "units": int(quiet + (1 if i % 2 else -1)), "price": price}
        )  # fmt: skip
    for week in MARCH:
        rows.append(
            {"week": week, "store_id": store, "product_id": product,
             "units": int(promo),
             "price": promo_price if promo_price is not None else price}
        )  # fmt: skip
    return rows


def compliance(store: str, complies: bool, visits: int = 2) -> dict[str, Any]:
    return {
        "agreement_id": "A001",
        "month": "2026-03",
        "store_id": store,
        "visits": visits,
        "complies": complies,
        "visit_ids": f"V-{store}-1|V-{store}-2" if visits else "",
    }


def agreement(stores: list[str], fee: float = 100.0) -> dict[str, Any]:
    return {
        "agreement_id": "A001",
        "retailer_id": "R01",
        "mechanic": "display",
        "start": dt.date(2026, 3, 1),
        "end": dt.date(2026, 3, 31),
        "stores": stores,
        "products": ["P1"],
        "monthly_fee": fee,
        "source_file": {
            "monthly_fee": "A001_amend_1",
            "start": "A001",
            "end": "A001",
        },
    }


def run(
    rows: list[dict[str, Any]],
    stores: list[str],
    *,
    fee: float = 100.0,
    kept: list[dict[str, Any]] | None = None,
    as_of: str = "2026-12-15",
    **settings: Any,
) -> tuple[EstimatePromoRoiOutput, Store]:
    store = Store()
    store.meta = {"as_of_date": as_of}
    store.write("clean.sales_weekly", rows)
    if kept is not None:
        store.write("kpi.store_month_compliance", kept)
    inputs = EstimatePromoRoiInput.model_validate(
        {"agreements": [agreement(stores, fee)], "tables": {}}
    )
    out = EstimatePromoRoi().run(inputs, make_context(store=store, settings=settings))
    return out.output, store


def test_a_promotion_that_sold_well_above_its_own_baseline_is_proposed_for_extension() -> (
    None
):
    out, store = run(sales("S1"), ["S1"], kept=[compliance("S1", True)])
    e = out.estimates[0]
    # 5 more units a week at 10, for 5 weeks: 250 over a baseline of 500
    assert e.revenue == 750.0 and e.baseline_revenue == 500.0
    assert e.incremental_revenue == 250.0 and e.lift_pct == 50.0
    assert e.months == 1 and e.fee_paid == 100.0
    assert e.roi_pct == 150.0 and e.confidence == "high"
    assert e.recommendation == "extend" and e.compliance_pct == 100.0
    table = store.query(
        "SELECT agreement_id, recommendation, roi_pct FROM kpi.promo_roi"
    )
    assert table == [
        {"agreement_id": "A001", "recommendation": "extend", "roi_pct": 150.0}
    ]


def test_a_market_wide_rise_is_not_credited_to_the_promotion() -> None:
    # S2 has no promotion, yet sells 15 in March as well: the whole market rose
    rows = sales("S1") + sales("S2")
    kept = [compliance("S1", True)]
    adjusted, _ = run(rows, ["S1"], kept=kept, min_market_pairs=1)
    plain, _ = run(rows, ["S1"], kept=kept, adjust_for_market=False)
    assert plain.estimates[0].incremental_revenue == 250.0
    assert abs(adjusted.estimates[0].incremental_revenue) < 25.0
    assert adjusted.estimates[0].recommendation != "extend"


def test_each_pass_of_the_market_fit_shrinks_the_wrongly_credited_rise() -> None:
    rows = sales("S1") + sales("S2")
    kept = [compliance("S1", True)]
    credited = [
        abs(
            run(rows, ["S1"], kept=kept, min_market_pairs=1, market_passes=n)[0]
            .estimates[0]
            .incremental_revenue
        )
        for n in (1, 2, 4)
    ]
    assert credited[0] > credited[1] > credited[2]


def test_the_market_index_waits_for_enough_pairs() -> None:
    rows = sales("S1") + sales("S2")
    out, _ = run(rows, ["S1"], kept=[compliance("S1", True)], min_market_pairs=20)
    assert out.estimates[0].incremental_revenue == 250.0


def test_fees_that_the_extra_margin_does_not_cover_mean_renegotiate() -> None:
    out, _ = run(sales("S1"), ["S1"], fee=1000.0, kept=[compliance("S1", True)])
    e = out.estimates[0]
    assert e.roi_pct == -75.0 and e.confidence == "high"
    assert e.recommendation == "renegotiate"


def test_the_gross_margin_scales_the_return() -> None:
    out, _ = run(
        sales("S1"), ["S1"], kept=[compliance("S1", True)], gross_margin_pct=40.0
    )
    e = out.estimates[0]
    assert e.incremental_margin == 100.0 and e.roi_pct == 0.0


def test_a_price_cut_counts_the_revenue_it_gave_away() -> None:
    out, _ = run(sales("S1", promo_price=8.0), ["S1"], kept=[compliance("S1", True)])
    # 15 units at 8 is 120 a week against a baseline of 100
    assert out.estimates[0].incremental_revenue == 100.0
    assert out.estimates[0].incremental_units == 25.0


def test_stores_that_did_not_run_it_give_fix_execution_with_the_revenue_missed() -> (
    None
):
    rows = sales("S1") + sales("S2", promo=10)
    kept = [compliance("S1", True), compliance("S2", False)]
    out, _ = run(rows, ["S1", "S2"], kept=kept)
    e = out.estimates[0]
    assert e.compliance_pct == 50.0
    # S1 rose 50% over its baseline; S2 at that rate would have earned 250 more
    assert e.missed_revenue == 250.0 and out.missed_revenue_total == 250.0
    assert e.recommendation == "fix_execution"
    visits = [x for x in e.evidence if x.source == "visits"]
    assert [x.id for x in visits] == ["V-S2-1"]
    assert visits[0].quote == "S2 did not comply in 2026-03"


def test_an_unvisited_store_is_unknown_not_failed() -> None:
    rows = sales("S1") + sales("S2", promo=10)
    kept = [compliance("S1", True), compliance("S2", False, visits=0)]
    out, _ = run(rows, ["S1", "S2"], kept=kept)
    e = out.estimates[0]
    assert e.compliance_pct == 100.0 and e.missed_revenue == 0.0
    assert e.recommendation != "fix_execution"


def test_pairs_without_enough_quiet_weeks_give_not_enough_data() -> None:
    out, _ = run(
        sales("S1", quiet_weeks=QUIET[:2]), ["S1"], kept=[compliance("S1", True)]
    )
    e = out.estimates[0]
    assert e.coverage_pct == 0.0 and e.weeks_measured == 0
    assert e.recommendation == "not_enough_data" and e.fee_paid == 0.0


def test_weeks_after_the_as_of_date_are_not_counted() -> None:
    out, _ = run(sales("S1"), ["S1"], kept=[compliance("S1", True)], as_of="2026-03-15")
    # Only 2 and 9 March are on or before the 15th
    assert out.estimates[0].weeks_measured == 2


def test_it_cites_the_files_that_set_the_fee_and_dates() -> None:
    out, _ = run(sales("S1"), ["S1"], kept=[compliance("S1", True)])
    cited = [(x.source, x.id) for x in out.estimates[0].evidence]
    assert cited == [("agreements", "A001_amend_1"), ("agreements", "A001")]


def test_without_the_compliance_table_it_still_estimates_the_return() -> None:
    out, _ = run(sales("S1"), ["S1"])
    e = out.estimates[0]
    assert e.compliance_pct is None and e.missed_revenue == 0.0
    assert e.roi_pct == 150.0


def test_it_records_one_decision_per_agreement_with_the_reason() -> None:
    store = Store()
    store.meta = {"as_of_date": "2026-12-15"}
    store.write("clean.sales_weekly", sales("S1"))
    result = EstimatePromoRoi().run(
        EstimatePromoRoiInput.model_validate({"agreements": [agreement(["S1"])]}),
        make_context(store=store),
    )
    assert [(d.subject, d.decision) for d in result.record.decisions] == [
        ("A001", "extend")
    ]
    assert result.output.recommendations == {"extend": 1}


@pytest.mark.parametrize("field", ["deduction_id", "finding"])
def test_its_input_refuses_fields_it_does_not_know(field: str) -> None:
    with pytest.raises(ValueError):
        EstimatePromoRoiInput.model_validate(
            {"agreements": [], "tables": {}, field: "x"}
        )
