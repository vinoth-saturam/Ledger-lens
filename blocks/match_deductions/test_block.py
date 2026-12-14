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


def test_naming_a_readable_and_an_unreadable_agreement_is_unclear_not_half_matched() -> (
    None
):
    """Two promotions, one file unreadable: matching only the readable one would judge the
    deduction against half its stores and fee, and could file it wrongly."""
    m = run([ded("D1", "R01", "promo A001 A-009")], unreadable=["A009"])
    assert m["D1"].unclear and m["D1"].agreement_ids == []
    assert m["D1"].candidates == ["A001", "A009"]


def test_a_readable_id_with_a_code_no_readable_agreement_has_is_unclear_when_a_file_is_unreadable() -> (
    None
):
    """The code may belong to the unreadable file, which has no code we can read."""
    m = run([ded("D1", "R01", "A001 code QQQ9999")], unreadable=["A009"])
    assert m["D1"].unclear and m["D1"].agreement_ids == []
    assert "A001" in m["D1"].candidates and "A009" in m["D1"].candidates


def test_an_unreadable_file_elsewhere_does_not_hold_a_fully_readable_match() -> None:
    m = run([ded("D1", "R01", "A001 code KMV4821 and A002")], unreadable=["A009"])
    assert not m["D1"].unclear and m["D1"].agreement_ids == ["A001", "A002"]


def test_a_mistyped_id_or_code_is_unclear_with_candidates_not_fitted() -> None:
    m = run(
        [
            ded("D1", "R01", "promo A0O1 March", "S001"),  # OCR swap of A001
            ded("D2", "R01", "promo A01 March", "S001"),  # dropped character
            ded("D3", "R01", "promo A 001 March", "S001"),  # stray space
            ded("D4", "R01", "code KMV 4821", "S001"),  # space inside the code
            ded("D5", "R01", "code KMV482", "S001"),  # dropped last digit
        ]
    )
    for did in ("D1", "D2", "D3", "D4", "D5"):
        assert m[did].unclear and m[did].agreement_ids == [], did
        assert m[did].candidates == ["A001"], did


def test_near_miss_can_be_turned_off() -> None:
    store = Store()
    store.write("clean.deductions", [ded("D1", "R01", "promo A0O1 March", "S001")])
    inputs = MatchDeductionsInput.model_validate(
        {"agreements": [agreement("A001", "R01", "KMV4821", ["S001"])]}
    )
    out = (
        MatchDeductions()
        .run(inputs, make_context(store=store, settings={"near_miss": False}))
        .output
    )
    assert not out.matches[0].unclear and out.matches[0].agreement_ids == ["A001"]


def test_a_different_valid_looking_id_is_not_a_near_miss() -> None:
    m = run([ded("D1", "R01", "promo deduction A003")])  # a whole other id, not a slip
    assert not m["D1"].unclear


def test_a_mistyped_second_id_beside_a_clean_one_is_unclear_with_both() -> None:
    # "A 002" is A002 after a stray space; A001 alone would be half of a two-promotion deduction.
    m = run([ded("D1", "R01", "promo A001 March scheme A 002")])
    assert m["D1"].unclear and m["D1"].agreement_ids == []
    assert m["D1"].candidates == ["A001", "A002"]


def test_a_dropped_character_in_the_second_code_is_unclear_with_both() -> None:
    m = run([ded("D1", "R01", "KMV4821 and ABC111")])  # ABC1111 lost a character
    assert m["D1"].unclear and m["D1"].candidates == ["A001", "A002"]


def test_two_clean_names_and_one_clean_name_stay_matched() -> None:
    m = run(
        [
            ded("D1", "R01", "promo A001 and A002"),
            ded("D2", "R01", "promo A001 March invoice INV-363351"),
        ]
    )
    assert not m["D1"].unclear and m["D1"].agreement_ids == ["A001", "A002"]
    assert not m["D2"].unclear and m["D2"].agreement_ids == ["A001"]


def test_the_second_name_check_follows_the_near_miss_setting() -> None:
    store = Store()
    store.write("clean.deductions", [ded("D1", "R01", "A001 and A 002")])
    inputs = MatchDeductionsInput.model_validate(
        {
            "agreements": [
                agreement("A001", "R01", "KMV4821", ["S001"]),
                agreement("A002", "R01", "ABC1111", ["S009"]),
            ]
        }
    )
    out = (
        MatchDeductions()
        .run(inputs, make_context(store=store, settings={"near_miss": False}))
        .output
    )
    assert not out.matches[0].unclear and out.matches[0].agreement_ids == ["A001"]
