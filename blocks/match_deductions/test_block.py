from __future__ import annotations

import datetime as dt
from typing import Any

from contract.block import make_context
from contract.store import Store

from .block import MatchDeductions, MatchDeductionsInput


def agreement(aid: str, retailer: str, code: str, stores: list[str]) -> dict[str, Any]:
    return {
        "agreement_id": aid,
        "retailer_id": retailer,
        "promo_code": code,
        "start": dt.date(2026, 1, 1),
        "end": dt.date(2026, 6, 30),
        "stores": stores,
    }


def ded(did: str, retailer: str, text: str, cited: str = "S001") -> dict[str, Any]:
    return {
        "deduction_id": did,
        "retailer_id": retailer,
        "period_start": dt.date(2026, 3, 1),
        "stores_cited": cited,
        "reference_text": text,
    }


def run(
    rows: list[dict[str, Any]], unreadable: list[str] | None = None
) -> dict[str, Any]:
    store = Store()
    store.write("clean.deductions", rows)
    inputs = MatchDeductionsInput.model_validate(
        {
            "agreements": [
                agreement("A001", "R01", "KMV4821", ["S001", "S002"]),
                agreement("A002", "R01", "ABC1111", ["S009"]),
                agreement("A003", "R02", "XYZ2222", ["S001"]),
            ],
            "unreadable": unreadable or [],
        }
    )
    out = MatchDeductions().run(inputs, make_context(store=store)).output
    return {m.deduction_id: m for m in out.matches}


def test_every_naming_form_matches_and_the_code_of_the_same_agreement_counts_once() -> (
    None
):
    m = run(
        [
            ded("D1", "R01", "Promo deduction a001 TPR"),
            ded("D2", "R01", "co-op fee KMV-4821 stores S001"),
            ded("D3", "R01", "Agmt A-001 code kmv4821"),
        ]
    )
    assert m["D1"].agreement_ids == ["A001"] and m["D1"].method == "named_id"
    assert m["D2"].agreement_ids == ["A001"] and m["D2"].method == "named_code"
    assert m["D3"].agreement_ids == ["A001"] and not m["D3"].unclear


def test_a_name_found_in_no_agreement_of_its_retailer_is_no_agreement() -> None:
    # A003 belongs to R02, so for R01 it is an unknown name: no fit fallback.
    m = run(
        [ded("D1", "R01", "promo deduction A003"), ded("D2", "R01", "code QQQ9999")]
    )
    assert m["D1"].agreement_ids == [] and not m["D1"].unclear
    assert m["D2"].agreement_ids == [] and m["D2"].named == ["QQQ9999"]


def test_an_unnamed_reference_is_fitted_by_stores_and_period() -> None:
    m = run(
        [
            ded("D1", "R01", "short pay Mar-26", "S001|S002"),
            ded("D2", "R01", "short pay", "S777"),
        ]
    )
    assert m["D1"].agreement_ids == ["A001"] and m["D1"].method == "fit"
    assert m["D2"].agreement_ids == [] and not m["D2"].unclear


def test_naming_an_unreadable_agreement_is_unclear_not_no_agreement() -> None:
    m = run([ded("D1", "R01", "promo A009")], unreadable=["A009"])
    assert m["D1"].unclear and m["D1"].candidates == ["A009"]
