from __future__ import annotations

import datetime as dt
from typing import Any

import pytest
from pydantic import ValidationError

from contract.block import make_context

from .block import CapFilingsPerRun, CapFilingsPerRunInput, DeductionRecord


def rec(did: str, day: int, route: str = "auto_filed", **kw: Any) -> dict[str, Any]:
    return {
        "deduction_id": did,
        "retailer_id": "R01",
        "month": "2026-03",
        "date": dt.date(2026, 4, day),
        "agreement_ids": ["A001"],
        "finding": "invalid",
        "reason": "wrong_stores",
        "disputable_amount": 1000.0,
        "route": route,
        "evidence": [],
        **kw,
    }


def run(records: list[dict[str, Any]], cap: int | None) -> dict[str, DeductionRecord]:
    payload = CapFilingsPerRunInput.model_validate({"records": records})
    out = CapFilingsPerRun().run(payload, make_context(settings={"cap": cap})).output
    return {r.deduction_id: r for r in out.records}


ROWS = [
    rec("D1", 1),
    rec("D2", 5),
    rec("D3", 9),
    rec("D4", 3, "analyst", exception="NO_AGREEMENT"),
    rec("D5", 2, "none", finding="valid"),
]


def test_with_no_cap_nothing_changes() -> None:
    got = run(ROWS, None)
    assert [got[k].route for k in ("D1", "D2", "D3", "D4", "D5")] == [
        "auto_filed"
    ] * 3 + ["analyst", "none"]


def test_a_cap_keeps_the_oldest_and_holds_the_newest_with_per_run_cap() -> None:
    got = run(ROWS, 2)
    assert got["D1"].route == got["D2"].route == "auto_filed"
    held = got["D3"]
    assert held.route == "analyst" and held.exception == "PER_RUN_CAP"
    assert (held.finding, held.reason, held.disputable_amount) == (
        "invalid",
        "wrong_stores",
        1000.0,
    )


def test_only_automatic_filings_count_towards_the_cap() -> None:
    got = run(ROWS, 3)  # three filings, cap three: none held
    assert {r.route for k, r in got.items() if k in ("D1", "D2", "D3")} == {
        "auto_filed"
    }
    assert got["D4"].exception == "NO_AGREEMENT"  # untouched


def test_cap_zero_holds_everything_and_a_tie_on_date_holds_the_higher_id() -> None:
    assert {r.route for k, r in run(ROWS, 0).items() if k in ("D1", "D2", "D3")} == {
        "analyst"
    }
    got = run([rec("D1", 1), rec("D2", 1)], 1)
    assert got["D1"].route == "auto_filed" and got["D2"].exception == "PER_RUN_CAP"


def test_a_negative_cap_is_refused() -> None:
    with pytest.raises(ValidationError):
        run(ROWS, -1)
