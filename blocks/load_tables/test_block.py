from __future__ import annotations

import importlib.util
import sys
from decimal import Decimal
from pathlib import Path

import pytest

from contract.block import make_context
from contract.store import Store

from .block import LoadTables, LoadTablesInput

ROOT = Path(__file__).resolve().parents[2]


def small_store() -> Store:
    store = Store()
    store.meta = {"as_of_date": "2026-12-15"}
    store.load_rows(
        "raw.retailers", [{"retailer_id": "R01", "name": "Amberwell Stores"}]
    )
    store.load_rows(
        "raw.stores",
        [
            {
                "store_id": "S001",
                "retailer_id": "R01",
                "region": "north",
                "cluster": "R01-N1",
            },
            {
                "store_id": "S002",
                "retailer_id": "R01",
                "region": "moon",
                "cluster": "R01-N1",
            },
        ],
    )
    store.load_rows(
        "raw.products",
        [
            {
                "product_id": "P001",
                "brand": "Sunvale",
                "category": "dairy",
                "list_price": 25.5,
            }
        ],
    )
    good = {
        "deduction_id": "D0001",
        "retailer_id": "R01",
        "invoice_id": "INV-100001",
        "date": "2026-04-10",
        "period_start": "2026-03-01",
        "period_end": "2026-03-31",
        "amount": 1000.5,
        "stores_cited": "S001",
        "reference_text": "co-op fee A-001",
    }
    store.load_rows(
        "raw.deductions",
        [
            good,
            {**good, "deduction_id": "D0002", "stores_cited": "S001|S999"},
            {**good, "deduction_id": "D0003", "period_end": "2026-03-30"},
            {**good, "deduction_id": "D0004", "amount": -5},
            {**good, "deduction_id": "D0001"},
        ],
    )
    visit = {
        "visit_id": "V00001",
        "store_id": "S001",
        "date": "2026-03-05",
        "display_present": True,
        "shelf_share_pct": 20.5,
        "promo_price_seen": None,
        "out_of_stock": False,
        "rep_notes": None,
    }
    store.load_rows(
        "raw.visits",
        [visit, {**visit, "visit_id": "V00002", "shelf_share_pct": 140.0}],
    )
    store.load_rows(
        "raw.sales_weekly",
        [
            {
                "week": "2026-03-02",
                "store_id": "S001",
                "product_id": "P001",
                "units": 4,
                "price": 25.5,
            },
            {
                "week": "2026-03-03",
                "store_id": "S001",
                "product_id": "P001",
                "units": 4,
                "price": 25.5,
            },
        ],
    )
    return store


def test_good_rows_are_typed_and_bad_rows_are_listed() -> None:
    store = small_store()
    result = LoadTables().run(LoadTablesInput(), make_context(store=store))
    out = result.output
    assert out.tables["deductions"] == 1
    assert out.tables["stores"] == 1  # S002 has a region outside the list
    assert out.tables["visits"] == 1
    assert out.tables["sales_weekly"] == 1  # 2026-03-03 is not a Monday
    ded = store.query("SELECT * FROM clean.deductions")
    assert ded[0]["month"] == "2026-03"
    assert ded[0]["amount"] == Decimal("1000.50")
    visit = store.query("SELECT * FROM clean.visits")[0]
    assert visit["promo_price_seen"] is None and visit["display_present"] is True
    issues = store.query('SELECT "table", row_id, problem FROM clean.load_issues')
    found = {(i["table"], i["row_id"]) for i in issues}
    assert ("deductions", "D0002") in found  # unknown store
    assert ("deductions", "D0003") in found  # period_end is not the month end
    assert ("deductions", "D0004") in found  # negative amount
    assert ("deductions", "D0001") in found  # duplicate key
    assert ("stores", "S002") in found
    assert ("visits", "V00002") in found
    assert out.issues == len(issues)
    assert any(d.subject == "deductions" for d in result.record.decisions)


def test_a_cited_store_of_another_retailer_is_flagged() -> None:
    store = small_store()
    store.load_rows(
        "raw.retailers",
        [
            {"retailer_id": "R01", "name": "Amberwell Stores"},
            {"retailer_id": "R02", "name": "Brightcart Hypermarkets"},
        ],
    )
    store.load_rows(
        "raw.deductions",
        [
            {
                "deduction_id": "D0001",
                "retailer_id": "R02",
                "invoice_id": "INV-100001",
                "date": "2026-04-10",
                "period_start": "2026-03-01",
                "period_end": "2026-03-31",
                "amount": 10.0,
                "stores_cited": "S001",
                "reference_text": "x",
            }
        ],
    )
    LoadTables().run(
        LoadTablesInput(),
        make_context(store=store, settings={"required_tables": []}),
    )
    problems = store.query(
        "SELECT problem FROM clean.load_issues WHERE row_id = 'D0001'"
    )
    assert any("another retailer" in p["problem"] for p in problems)


def test_a_folder_where_no_deduction_loads_stops_the_run() -> None:
    store = small_store()
    store.load_rows(
        "raw.deductions",
        [
            {
                "deduction_id": "D001",
                "retailer_id": "R01",
                "invoice_id": "INV-100001",
                "date": "2026-03-10",
                "period_start": "2026-03-01",
                "period_end": "2026-03-10",
                "amount": 10.0,
                "stores_cited": "S001",
                "reference_text": "x",
            }
        ],
    )
    with pytest.raises(ValueError, match="kept no rows of \\['deductions'\\]"):
        LoadTables().run(LoadTablesInput(), make_context(store=store))
    # the same folder is accepted when the table is not required
    result = LoadTables().run(
        LoadTablesInput(), make_context(store=store, settings={"required_tables": []})
    )
    assert result.output.tables["deductions"] == 0


def test_a_missing_column_fails_loudly() -> None:
    store = Store()
    store.load_rows("raw.retailers", [{"retailer_id": "R01"}])
    with pytest.raises(ValueError, match="lacks columns"):
        LoadTables().run(LoadTablesInput(), make_context(store=store))


def test_generated_data_loads_without_a_single_issue(tmp_path: Path) -> None:
    sys.path.insert(0, str(ROOT / "data"))
    spec = importlib.util.spec_from_file_location(
        "cpg_generate", ROOT / "data" / "generate.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["cpg_generate"] = module
    spec.loader.exec_module(module)
    module.generate(42, tmp_path / "d")
    store = Store()
    store.load_dir(tmp_path / "d")
    result = LoadTables().run(LoadTablesInput(), make_context(store=store))
    assert result.output.issues == 0
    assert result.output.tables["deductions"] == 600
    assert result.output.tables["sales_weekly"] > 300000
    raw_visits = store.query("SELECT count(*) AS n FROM raw.visits")[0]["n"]
    assert result.output.tables["visits"] == raw_visits
