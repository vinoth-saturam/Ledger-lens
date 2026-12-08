from __future__ import annotations

import datetime as dt
from typing import Any

from contract.block import make_context
from contract.store import Store

from .block import ComputeComplianceKpis, ComputeComplianceKpisInput


def visit(
    vid: str,
    store: str = "S001",
    *,
    display: bool | None = True,
    price: bool | None = None,
    share: float | None = None,
    oos: bool | None = False,
) -> dict[str, Any]:
    return {
        "visit_id": vid,
        "store_id": store,
        "month": "2026-03",
        "display_present": display,
        "shelf_share_pct": share,
        "promo_price_seen": price,
        "out_of_stock": oos,
    }


def agreement(
    mechanic: str = "display", stores: list[str] | None = None
) -> dict[str, Any]:
    return {
        "agreement_id": "A001",
        "mechanic": mechanic,
        "start": dt.date(2026, 3, 1),
        "end": dt.date(2026, 3, 31),
        "stores": stores or ["S001"],
        "products": ["P001"],
        "threshold_pct": 50.0,
        "shelf_share_pct": 20.0 if mechanic == "shelf_placement" else None,
    }


def run(
    visits: list[dict[str, Any]],
    *,
    mechanic: str = "display",
    stores: list[str] | None = None,
    flags: list[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], Store]:
    store = Store()
    store.meta = {"as_of_date": "2026-12-15"}
    store.write("clean.visits", visits)
    store.write(
        "clean.sales_weekly",
        [
            {
                "week": dt.date(2026, 2, 23),
                "store_id": "S001",
                "product_id": "P001",
                "units": 10,
                "price": 5.0,
            },
            {
                "week": dt.date(2026, 3, 2),
                "store_id": "S001",
                "product_id": "P001",
                "units": 15,
                "price": 4.0,
            },
        ],
    )
    inputs = ComputeComplianceKpisInput.model_validate(
        {"agreements": [agreement(mechanic, stores)], "note_flags": flags or []}
    )
    ComputeComplianceKpis().run(inputs, make_context(store=store))
    rows = store.query("SELECT * FROM kpi.store_month_compliance ORDER BY store_id")
    return rows, store


def flag(vid: str, **kw: Any) -> dict[str, Any]:
    return {"visit_id": vid, "store_id": "S001", "date": dt.date(2026, 3, 5), **kw}


def test_exactly_half_is_not_more_than_half() -> None:
    rows, _ = run([visit("V1"), visit("V2", display=False)])
    assert rows[0]["mechanic_shown"] == 1 and rows[0]["complies"] is False
    rows, _ = run([visit("V1"), visit("V2"), visit("V3", display=False)])
    assert rows[0]["complies"] is True


def test_an_empty_value_never_shows_and_empty_out_of_stock_is_not_out_of_stock() -> (
    None
):
    rows, _ = run([visit("V1", display=None)])
    assert rows[0]["mechanic_shown"] == 0 and rows[0]["complies"] is False
    rows, _ = run([visit("V1", oos=None)])
    assert rows[0]["out_of_stock"] == 0 and rows[0]["complies"] is True


def test_out_of_stock_on_more_than_half_the_visits_fails_the_store() -> None:
    rows, _ = run([visit("V1", oos=True), visit("V2", oos=True), visit("V3")])
    assert rows[0]["out_of_stock"] == 2 and rows[0]["complies"] is False
    rows, _ = run(
        [visit("V1", oos=True), visit("V2"), visit("V3"), visit("V4", oos=True)]
    )
    assert rows[0]["out_of_stock"] == 2 and rows[0]["complies"] is True  # exactly half


def test_a_note_turns_a_ticked_box_off_and_keeps_the_visit_and_quote() -> None:
    visits = [visit("V1"), visit("V2")]
    rows, _ = run(
        visits, flags=[flag("V1", denies_display=True, quote="no end-cap set up")]
    )
    assert rows[0]["mechanic_shown"] == 1 and rows[0]["complies"] is False
    assert rows[0]["override_visit_ids"] == "V1"
    assert rows[0]["note_quote"] == "no end-cap set up"
    assert rows[0]["visit_ids"] == "V1|V2"


def test_a_note_never_turns_an_unticked_box_on_and_the_other_mechanic_is_ignored() -> (
    None
):
    rows, _ = run(
        [visit("V1", display=False)], flags=[flag("V1", quote="display looks good")]
    )
    assert rows[0]["mechanic_shown"] == 0
    rows, _ = run(
        [visit("V1")], flags=[flag("V1", denies_price=True, quote="regular price")]
    )
    assert rows[0]["complies"] is True and rows[0]["override_visit_ids"] == ""


def test_shelf_share_is_compared_with_the_agreed_share_and_never_overridden() -> None:
    visits = [visit("V1", share=20.0), visit("V2", share=19.9), visit("V3", share=None)]
    rows, _ = run(
        visits, mechanic="shelf_placement", flags=[flag("V1", denies_display=True)]
    )
    assert (
        rows[0]["mechanic_shown"] == 1
    )  # only V1: 20.0 reaches 20; the note is ignored
    assert rows[0]["complies"] is False


def test_an_unclear_note_is_marked_only_when_it_would_change_the_result() -> None:
    rows, _ = run([visit("V1"), visit("V2")], flags=[flag("V1", unclear=True)])
    assert rows[0]["complies"] is True and rows[0]["note_unclear"] is True
    rows, _ = run(
        [visit("V1"), visit("V2"), visit("V3")], flags=[flag("V1", unclear=True)]
    )
    assert rows[0]["complies"] is True and rows[0]["note_unclear"] is False


def test_unvisited_stores_are_listed_and_the_agreement_rolls_up() -> None:
    rows, store = run([visit("V1")], stores=["S001", "S002", "S003"])
    assert [(r["store_id"], r["visits"]) for r in rows] == [
        ("S001", 1),
        ("S002", 0),
        ("S003", 0),
    ]
    assert rows[1]["complies"] is False
    agg = store.query("SELECT * FROM kpi.agreement_month_compliance")[0]
    assert agg["stores_in_scope"] == 3 and agg["stores_visited"] == 1
    assert agg["stores_complying"] == 1 and agg["compliance_rate"] == 1.0
    assert agg["enough_visits"] is False  # 1 * 2 < 3


def test_sales_lift_compares_promotion_weeks_with_the_weeks_before() -> None:
    _, store = run([visit("V1")])
    lift = store.query("SELECT * FROM kpi.promo_sales_lift")
    assert len(lift) == 1 and lift[0]["units"] == 15 and lift[0]["baseline_units"] == 10
    assert round(lift[0]["lift_pct"], 6) == 50.0


def test_the_bulk_write_gives_the_same_tables_as_the_row_by_row_write() -> None:
    visits = [visit("V1"), visit("V2", display=False), visit("V3", "S002")]
    flags = [flag("V1", denies_display=True, quote="it's gone, no display")]
    tables = ("store_month_compliance", "agreement_month_compliance")
    seen = []
    for bulk in (False, True):
        store = Store()
        store.meta = {"as_of_date": "2026-12-15"}
        store.write("clean.visits", visits)
        ComputeComplianceKpis().run(
            ComputeComplianceKpisInput.model_validate(
                {
                    "agreements": [agreement(stores=["S001", "S002"])],
                    "note_flags": flags,
                }
            ),
            make_context(
                store=store, settings={"bulk_write": bulk, "include_sales_lift": False}
            ),
        )
        seen.append(
            {
                t: (
                    store.query(f"SELECT * FROM kpi.{t} ORDER BY ALL"),
                    store.query(f"DESCRIBE kpi.{t}"),
                )
                for t in tables
                if f"kpi.{t}" in store.tables()
            }
        )
    assert seen[0] == seen[1] and "store_month_compliance" in seen[0]


def test_values_of_another_type_or_nan_are_not_bulk_written() -> None:
    from .block import bulk_ok

    assert not bulk_ok([{"n": 1}, {"n": 1.5}], ["n"], ["BIGINT"])
    assert not bulk_ok([{"x": float("nan")}], ["x"], ["DOUBLE"])
    assert bulk_ok([{"a": "it's fine", "n": None}], ["a", "n"], ["VARCHAR", "BIGINT"])


def test_a_note_with_a_semicolon_still_gives_the_same_tables() -> None:
    visits = [visit("V1"), visit("V2", display=False)]
    flags = [flag("V1", denies_display=True, quote="no display; shelf empty")]
    seen = []
    for bulk in (False, True):
        store = Store()
        store.meta = {"as_of_date": "2026-12-15"}
        store.write("clean.visits", visits)
        ComputeComplianceKpis().run(
            ComputeComplianceKpisInput.model_validate(
                {"agreements": [agreement()], "note_flags": flags}
            ),
            make_context(
                store=store, settings={"bulk_write": bulk, "include_sales_lift": False}
            ),
        )
        seen.append(
            store.query("SELECT * FROM kpi.store_month_compliance ORDER BY ALL")
        )
    assert seen[0] == seen[1] and seen[0][0]["note_quote"] == "no display; shelf empty"
