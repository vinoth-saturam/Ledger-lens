from __future__ import annotations

import datetime as dt
from pathlib import Path

from contract.block import make_context
from contract.store import Store

from .block import ParseAgreementTerms, ParseAgreementTermsInput

BASE = """# Promotion agreement A001

Start date: 1 December 2025. It expires on 31 July 2026.

It applies only in the following stores: S245, S253. Quote promo code UTE7860 on every claim. Fee: Rs. 1,49,500 per month.

Emberleaf Mart will run the promotion for Halvora. The compliance threshold is 50 per cent of visited stores.

In return for the fee the retailer provides price cut for the covered products. Every Ravenfield product is included.
Signed on 2 November 2025.
"""
AMEND = """# Amendment 1 to A001

The agreement now ends on 30 November 2026. The monthly fee is now 1.8 lakh.
"""
ODD = "# Promotion agreement A003\n\nThis one has no usable terms.\n"


def make_store(tmp_path: Path) -> Store:
    folder = tmp_path / "agreements"
    folder.mkdir()
    (folder / "A001.md").write_text(BASE, encoding="utf-8")
    (folder / "A001_amend_1.md").write_text(AMEND, encoding="utf-8")
    (folder / "A003.md").write_text(ODD, encoding="utf-8")
    store = Store()
    store.load_dir(tmp_path)
    store.write("clean.retailers", [{"retailer_id": "R05", "name": "Emberleaf Mart"}])
    store.write(
        "clean.products",
        [
            {"product_id": "P001", "brand": "Ravenfield", "category": "dairy"},
            {"product_id": "P002", "brand": "Ravenfield", "category": "snacks"},
            {"product_id": "P003", "brand": "Other", "category": "dairy"},
        ],
    )
    return store


def test_reads_base_and_amendment_and_lists_the_unreadable(tmp_path: Path) -> None:
    result = ParseAgreementTerms().run(
        ParseAgreementTermsInput(), make_context(store=make_store(tmp_path))
    )
    by_id = {t.file_id: t for t in result.output.terms}
    base = by_id["A001"]
    assert base.retailer_id == "R05"
    assert base.stores == ["S245", "S253"] and base.cluster is None
    assert base.start == dt.date(2025, 12, 1) and base.end == dt.date(2026, 7, 31)
    assert base.monthly_fee == 149500.0 and base.threshold_pct == 50.0
    assert base.promo_code == "UTE7860" and base.mechanic == "price_cut"
    assert base.products == ["P001", "P002"]  # brand with no category: all of it
    assert base.quotes["monthly_fee"].startswith("Fee: Rs. 1,49,500")
    amend = by_id["A001_amend_1"]
    assert amend.end == dt.date(2026, 11, 30) and amend.monthly_fee == 180000.0
    assert amend.start is None and amend.stores is None  # not changed here
    assert [u.file_id for u in result.output.unparsed] == ["A003"]
    assert "retailers found" in result.output.unparsed[0].why
