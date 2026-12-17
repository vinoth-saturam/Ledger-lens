from __future__ import annotations

import datetime as dt
from typing import Any

import pytest

from contract.block import make_context
from contract.store import Store

from .block import (
    TABLE,
    EstimatePromoPassThrough,
    EstimatePromoPassThroughInput,
    EstimatePromoPassThroughOutput,
    PassThrough,
)

# Six weeks at the regular price, then two months of promotion (five and four Mondays)
QUIET = [dt.date(2026, 1, 5) + dt.timedelta(weeks=i) for i in range(6)]
MARCH = [dt.date(2026, 3, 2) + dt.timedelta(weeks=i) for i in range(5)]
APRIL = [dt.date(2026, 4, 6) + dt.timedelta(weeks=i) for i in range(4)]


def weeks(
    when: list[dt.date], price: float, store: str = "S1", units: int = 10
) -> list[dict[str, Any]]:
    return [
        {"week": w, "store_id": store, "product_id": "P1", "units": units,
         "price": float(price)}
        for w in when
    ]  # fmt: skip


def agreement(**more: Any) -> dict[str, Any]:
    return {
        "agreement_id": "A001", "retailer_id": "R01", "mechanic": "price_cut",
        "start": "2026-03-01", "end": "2026-04-30", "stores": ["S1"], "products": ["P1"],
        "monthly_fee": 100.0,
        "source_file": {"monthly_fee": "A001_amend_1", "start": "A001", "end": "A001"},
        **more,
    }  # fmt: skip


def run(
    rows: list[dict[str, Any]],
    *agreements: dict[str, Any],
    compliance: list[dict[str, Any]] | None = None,
    list_price: float | None = 100.0,
    **settings: Any,
) -> tuple[EstimatePromoPassThroughOutput, Store]:
    store = Store()
    store.meta = {"as_of_date": "2026-12-15"}
    store.write("clean.sales_weekly", rows)
    if list_price is not None:
        store.write("clean.products", [{"product_id": "P1", "list_price": list_price}])
    if compliance:
        store.write("kpi.agreement_month_compliance", compliance)
    inputs = EstimatePromoPassThroughInput.model_validate(
        {"agreements": list(agreements) or [agreement()]}
    )
    ctx = make_context(store=store, settings=settings)
    return EstimatePromoPassThrough().run(inputs, ctx).output, store


def one(rows: list[dict[str, Any]], **more: Any) -> PassThrough:
    (found,) = run(rows, **more)[0].estimates
    return found


def month(name: str, rate: float, enough: bool = True) -> dict[str, Any]:
    return {
        "agreement_id": "A001", "month": name, "compliance_rate": rate,
        "threshold_pct": 60.0, "enough_visits": enough,
    }  # fmt: skip


def test_the_discount_is_set_against_the_fee() -> None:
    # 9 weeks x 10 units x 1 off = 90 of discount for two months at 100
    out, store = run(weeks(QUIET, 10) + weeks(MARCH + APRIL, 9))
    e = out.estimates[0]
    assert (e.months, e.fee_paid, e.discount_amount) == (2, 200.0, 90.0)
    assert (e.pass_through_pct, e.not_passed_on_amount) == (45.0, 110.0)
    assert (e.live_weeks_pct, e.promo_units) == (100.0, 90.0)
    assert (e.fee_per_promo_unit, e.discount_per_promo_unit_amount) == (2.22, 1.0)
    assert e.fee_if_paid_per_unit == 90.0
    assert e.suggestion == "pay_per_unit" and "45%" in e.why
    assert [x.id for x in e.evidence] == ["A001_amend_1", "A001"]
    assert (out.fee_total, out.reached_shoppers_total) == (200.0, 90.0)
    row = store.query(f"SELECT * FROM {TABLE}")[0]
    assert row["not_passed_on_amount"] == 110.0 and "stores" not in row


def test_the_regular_price_is_the_stores_own_then_the_list_price() -> None:
    # The store normally sells at 10 although the list says 100: the discount is 1, not 91
    assert one(weeks(QUIET, 10) + weeks(MARCH, 9)).discount_amount == 50.0
    # Too few normal weeks: the list price stands in
    few = weeks(QUIET[:2], 10) + weeks(MARCH, 9)
    assert one(few, list_price=12.0).discount_amount == 150.0
    unknown = one(few, list_price=None)
    assert unknown.suggestion == "not_enough_data" and "only 0%" in unknown.why


def test_weeks_at_full_price_suggest_paying_for_the_live_ones() -> None:
    # Live in 5 of 9 weeks: 5 x 10 x 3 = 150 of 200; those weeks' share of the fee is about 111
    e = one(weeks(QUIET, 10) + weeks(MARCH, 7) + weeks(APRIL, 10))
    assert e.live_weeks_pct == 55.6 and e.pass_through_pct == 75.0
    assert e.suggestion == "pay_for_live_weeks"
    # A cent below the regular price is not a promotion
    assert one(weeks(QUIET, 10) + weeks(MARCH, 9.99)).live_weeks_pct == 0.0


@pytest.mark.parametrize(
    ("price", "suggestion"), [(7.5, "keep"), (5.0, "invest"), (9.9, "pay_per_unit")]
)
def test_the_suggestion_follows_the_share_passed_on(
    price: float, suggestion: str
) -> None:
    e = one(weeks(QUIET, 10) + weeks(MARCH + APRIL, price))
    assert e.suggestion == suggestion
    assert (e.not_passed_on_amount > 0) == (suggestion == "pay_per_unit")
    assert e.fee_if_paid_per_unit <= e.fee_paid


def test_months_that_can_be_disputed_are_set_apart() -> None:
    rows = weeks(QUIET, 10) + weeks(MARCH, 9) + weeks(APRIL, 10)
    # March gave 50 for 100, April nothing for 100: the gap is 150
    assert one(rows).gap_beyond_disputes_amount == 150.0
    failed = one(rows, compliance=[month("2026-03", 0.6), month("2026-04", 0.2)])
    assert (failed.not_passed_on_amount, failed.disputable_months) == (150.0, 1)
    assert failed.gap_beyond_disputes_amount == 50.0
    # Too few visits: no dispute can be filed for it, so nothing is set apart
    unseen = one(rows, compliance=[month("2026-04", 0.2, enough=False)])
    assert unseen.disputable_months == 0


def test_a_retailer_that_gives_more_never_hides_one_that_gives_less() -> None:
    rows = (
        weeks(QUIET, 10) + weeks(MARCH + APRIL, 9)
        + weeks(QUIET, 10, "S2") + weeks(MARCH + APRIL, 4, "S2")
    )  # fmt: skip
    generous = agreement(agreement_id="A002", retailer_id="R02", stores=["S2"])
    out, _ = run(rows, agreement(), generous)
    assert out.discount_total > out.fee_total
    assert out.not_passed_on_total == 110.0 and out.reached_shoppers_total == 290.0


def test_only_fees_for_a_lower_price_are_measured() -> None:
    rows = weeks(QUIET, 10) + weeks(MARCH, 9)
    out, store = run(rows, agreement(mechanic="display"))
    assert out.estimates == [] and TABLE not in store.tables()


def test_an_agreement_with_no_sales_or_no_stores_is_said_to_be_unknown() -> None:
    e = one(weeks(QUIET, 10))
    assert e.suggestion == "not_enough_data" and e.fee_paid == 0.0
    out, _ = run(weeks(MARCH, 9), agreement(stores=[]))
    assert out.estimates[0].suggestion == "not_enough_data" and out.fee_total == 0.0


def test_the_stores_that_gave_least_come_first() -> None:
    rows = (
        weeks(QUIET, 10) + weeks(MARCH, 9) + weeks(QUIET, 10, "S2") + weeks(MARCH, 10, "S2")
    )  # fmt: skip
    (e,) = run(rows, agreement(stores=["S1", "S2"]))[0].estimates
    assert [(x.store_id, x.discount_amount) for x in e.stores] == [
        ("S2", 0.0), ("S1", 50.0),
    ]  # fmt: skip
    assert e.live_weeks_pct == 50.0
