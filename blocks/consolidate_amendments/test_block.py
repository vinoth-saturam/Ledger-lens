from __future__ import annotations

import datetime as dt
from typing import Any

from contract.block import make_context
from contract.store import Store

from .block import ConsolidateAmendments, ConsolidateAmendmentsInput


def file(file_id: str, number: int, **terms: Any) -> dict[str, Any]:
    return {
        "file_id": file_id,
        "agreement_id": file_id.split("_")[0],
        "amendment_no": number,
        **terms,
    }


BASE = {
    "retailer_id": "R01",
    "mechanic": "display",
    "products": ["P001"],
    "promo_code": "ABC1234",
    "start": dt.date(2026, 1, 1),
    "end": dt.date(2026, 6, 30),
    "monthly_fee": 100000.0,
    "threshold_pct": 50.0,
}


def run(terms: list[dict[str, Any]]):  # type: ignore[no-untyped-def]
    store = Store()
    store.load_rows(
        "raw.stores",
        [
            {"store_id": f"S00{i}", "retailer_id": "R01", "cluster": "R01-N1"}
            for i in range(1, 4)
        ],
    )
    store.write("clean.stores", store.query("SELECT * FROM raw.stores"))
    inputs = ConsolidateAmendmentsInput.model_validate({"terms": terms})
    return ConsolidateAmendments().run(inputs, make_context(store=store)).output


def test_highest_amendment_wins_per_term_and_remembers_the_file() -> None:
    out = run(
        [
            file(
                "A001",
                0,
                stores=["S001"],
                quotes={"monthly_fee": "Fee: 100000."},
                **BASE,
            ),
            file("A001_amend_2", 2, monthly_fee=300000.0),
            file("A001_amend_1", 1, monthly_fee=200000.0, end=dt.date(2026, 9, 30)),
        ]
    )
    a = out.agreements[0]
    assert a.monthly_fee == 300000.0 and a.source_file["monthly_fee"] == "A001_amend_2"
    assert a.end == dt.date(2026, 9, 30) and a.source_file["end"] == "A001_amend_1"
    assert a.start == dt.date(2026, 1, 1) and a.source_file["start"] == "A001"
    assert a.amendments == ["A001_amend_1", "A001_amend_2"]


def test_a_cluster_is_expanded_and_a_later_store_list_replaces_it() -> None:
    out = run([file("A001", 0, cluster="R01-N1", **BASE)])
    assert out.agreements[0].stores == ["S001", "S002", "S003"]
    out = run(
        [
            file("A001", 0, cluster="R01-N1", **BASE),
            file("A001_amend_1", 1, stores=["S002"]),
        ]
    )
    assert out.agreements[0].stores == ["S002"] and out.agreements[0].cluster is None


def test_an_agreement_without_a_readable_original_is_unreadable() -> None:
    out = run(
        [file("A002_amend_1", 1, monthly_fee=1.0), file("A003", 0, stores=["S001"])]
    )
    assert out.unreadable == ["A002", "A003"]  # A003 lacks most terms
    assert out.agreements == []
