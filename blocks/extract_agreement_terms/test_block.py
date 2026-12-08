from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

from contract.block import make_context
from contract.model import FakeModel
from contract.store import Store

from .block import ExtractAgreementTerms, ExtractAgreementTermsInput

AMEND = """# Amendment 1 to A001

From March 2026 onwards the retailer's fee is Rs. 1,80,000 a month, and the promotion
now runs through to the end of November 2026.
"""
BASE = """# Promotion agreement A002

Emberleaf Mart and Halvora agree a shelf promotion for Ravenfield dairy products.
It starts on 1 January 2026 and finishes in June 2026, in cluster R05-N1.
Claims quote code UTE7860. The fee is 2 lakh a month. Compliance of 60% of stores is
required, and the shelf share must reach 25 per cent.
"""


def make_store(tmp_path: Path) -> Store:
    folder = tmp_path / "agreements"
    folder.mkdir()
    (folder / "A001_amend_1.md").write_text(AMEND, encoding="utf-8")
    (folder / "A002.md").write_text(BASE, encoding="utf-8")
    store = Store()
    store.load_dir(tmp_path)
    store.write("clean.retailers", [{"retailer_id": "R05", "name": "Emberleaf Mart"}])
    store.write(
        "clean.products",
        [
            {"product_id": "P001", "brand": "Ravenfield", "category": "dairy"},
            {"product_id": "P002", "brand": "Ravenfield", "category": "snacks"},
        ],
    )
    return store


def inputs(*ids: str) -> ExtractAgreementTermsInput:
    return ExtractAgreementTermsInput.model_validate(
        {
            "terms": [{"file_id": "A009", "agreement_id": "A009", "amendment_no": 0}],
            "unparsed": [
                {"file_id": i, "agreement_id": i.split("_")[0], "why": "no cue"}
                for i in ids
            ],
        }
    )


def amend_answer(**changes: Any) -> str:
    form: dict[str, Any] = {
        "end": "2026-11-30",
        "monthly_fee_inr": 180000,
        "quotes": {
            "end": "now runs through to the end of November 2026",
            "monthly_fee": "the retailer's fee is Rs. 1,80,000 a month",
        },
    }
    form.update(changes)
    return json.dumps(form)


def run(tmp_path: Path, model: FakeModel | None, *ids: str):  # type: ignore[no-untyped-def]
    ctx = make_context(store=make_store(tmp_path), model=model)
    return ExtractAgreementTerms().run(inputs(*ids), ctx).output


def test_a_good_answer_fills_the_terms_with_checked_quotes(tmp_path: Path) -> None:
    out = run(tmp_path, FakeModel([amend_answer()]), "A001_amend_1")
    got = {t.file_id: t for t in out.terms}["A001_amend_1"]
    assert got.end == dt.date(2026, 11, 30) and got.monthly_fee == 180000.0
    assert got.parsed_by == "model" and not got.needs_review
    assert got.start is None  # not stated, so not changed
    assert out.needs_review == []


def test_a_wrong_answer_is_sent_back_and_the_repair_is_used(tmp_path: Path) -> None:
    bad = amend_answer(end="2026-11-15")  # not the last day of the month
    model = FakeModel([bad, amend_answer()])
    out = run(tmp_path, model, "A001_amend_1")
    assert {t.file_id: t for t in out.terms}["A001_amend_1"].end == dt.date(
        2026, 11, 30
    )
    assert len(model.calls) == 2
    assert "last day of a month" in model.seen[1][-1].content


def test_a_quote_that_is_not_in_the_file_is_rejected(tmp_path: Path) -> None:
    invented = amend_answer(quotes={"end": "ends 30 Nov", "monthly_fee": "fee 180000"})
    model = FakeModel([invented, invented, invented])
    out = run(tmp_path, model, "A001_amend_1")
    assert out.needs_review == ["A001_amend_1"]
    assert len(model.calls) == 3  # one answer and two repairs, then it gives up


def test_a_file_that_keeps_failing_is_a_placeholder_marked_needs_review(
    tmp_path: Path,
) -> None:
    out = run(tmp_path, FakeModel(["nonsense"] * 8), "A001_amend_1")
    got = {t.file_id: t for t in out.terms}["A001_amend_1"]
    assert got.needs_review and got.end is None and got.monthly_fee is None
    assert out.needs_review == ["A001_amend_1"]


def test_a_base_agreement_resolves_the_retailer_and_brand(tmp_path: Path) -> None:
    answer = json.dumps(
        {
            "retailer": "Emberleaf Mart",
            "cluster": "R05-N1",
            "brand": "Ravenfield",
            "category": "dairy",
            "mechanic": "shelf_placement",
            "start": "2026-01-01",
            "end": "2026-06-30",
            "monthly_fee_inr": 200000,
            "threshold_pct": 60,
            "shelf_share_pct": 25,
            "promo_code": "UTE7860",
            "quotes": {
                "retailer": "Emberleaf Mart and Halvora agree a shelf promotion",
                "cluster": "in cluster R05-N1",
                "products": "Ravenfield dairy products",
                "mechanic": "a shelf promotion",
                "start": "It starts on 1 January 2026",
                "end": "finishes in June 2026",
                "monthly_fee": "The fee is 2 lakh a month",
                "threshold_pct": "Compliance of 60% of stores",
                "shelf_share_pct": "the shelf share must reach 25 per cent",
                "promo_code": "Claims quote code UTE7860",
            },
        }
    )
    out = run(tmp_path, FakeModel([answer]), "A002")
    got = {t.file_id: t for t in out.terms}["A002"]
    assert got.retailer_id == "R05" and got.products == ["P001"]
    assert got.cluster == "R05-N1" and got.stores is None
    assert got.shelf_share_pct == 25.0 and out.needs_review == []


def test_without_a_model_every_unparsed_file_needs_review(tmp_path: Path) -> None:
    out = run(tmp_path, None, "A001_amend_1", "A002")
    assert out.needs_review == ["A001_amend_1", "A002"]
    assert all(t.needs_review for t in out.terms if t.file_id != "A009")
