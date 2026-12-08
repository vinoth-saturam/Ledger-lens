from __future__ import annotations

import datetime as dt
from typing import Any

import pytest

from contract.block import make_context
from contract.store import Store

from .block import DeductionRecord, RouteByLimits, RouteByLimitsInput

DAY = dt.date(2026, 4, 10)
PERIOD = dt.date(2026, 3, 1)


def finding(
    did: str,
    kind: str = "invalid",
    amount: float = 1000.0,
    **extra: Any,
) -> dict[str, Any]:
    reason = {"invalid": "wrong_stores", "partial": "over_fee"}.get(kind, "")
    return {
        "deduction_id": did,
        "agreement_ids": ["A001"],
        "finding": kind,
        "reason": reason,
        "disputable_amount": amount if kind in ("invalid", "partial") else 0.0,
        "evidence": [{"source": "deductions", "id": did}],
        **extra,
    }


def run(
    findings: list[dict[str, Any]],
    *,
    meta: dict[str, Any] | None = None,
    settings: dict[str, Any] | None = None,
) -> dict[str, DeductionRecord]:
    store = Store()
    store.meta = (
        meta if meta is not None else {"params": {"auto_file_limit_inr": 200000}}
    )
    store.write(
        "clean.deductions",
        [
            {
                "deduction_id": f["deduction_id"],
                "retailer_id": "R01",
                "date": DAY,
                "period_start": PERIOD,
            }
            for f in findings
        ],
    )
    inputs = RouteByLimitsInput.model_validate({"findings": findings})
    out = (
        RouteByLimits().run(inputs, make_context(store=store, settings=settings)).output
    )
    return {r.deduction_id: r for r in out.records}


def test_exactly_the_limit_is_filed_and_one_paisa_over_is_not() -> None:
    got = run([finding("D1", amount=200000.0), finding("D2", amount=200000.01)])
    assert got["D1"].route == "auto_filed" and got["D1"].exception is None
    assert got["D2"].route == "analyst" and got["D2"].exception == "OVER_LIMIT"


def test_valid_is_never_filed_whatever_its_amount() -> None:
    got = run([finding("D1", "valid"), finding("D2", "valid", disputable_amount=5.0)])
    assert {r.route for r in got.values()} == {"none"}
    assert all(r.exception is None for r in got.values())


def test_partial_is_filed_like_invalid() -> None:
    assert run([finding("D1", "partial", 70000.0)])["D1"].route == "auto_filed"


def test_no_agreement_and_insufficient_evidence_go_to_the_analyst() -> None:
    got = run([finding("D1", "no_agreement"), finding("D2", "insufficient_evidence")])
    assert (got["D1"].route, got["D1"].exception) == ("analyst", "NO_AGREEMENT")
    assert (got["D2"].route, got["D2"].exception) == (
        "analyst",
        "INSUFFICIENT_EVIDENCE",
    )


def test_an_exception_keeps_a_case_from_being_filed_and_keeps_its_finding() -> None:
    got = run(
        [
            finding("D1", exception="TERMS_NEEDS_REVIEW"),
            finding("D2", "valid", exception="AGENT_CAP"),
        ]
    )
    assert (got["D1"].route, got["D1"].exception, got["D1"].finding) == (
        "analyst",
        "TERMS_NEEDS_REVIEW",
        "invalid",
    )
    assert got["D1"].disputable_amount == 1000.0
    assert (got["D2"].route, got["D2"].exception) == (
        "analyst",
        "AGENT_CAP",
    )  # valid, but undecided


def test_a_fallback_decision_is_never_filed() -> None:
    got = run([finding("D1", decided_by="fallback")])
    assert got["D1"].route == "analyst" and got["D1"].exception == "MODEL_ERROR"


def test_a_still_unclear_finding_is_held_unless_the_setting_is_off() -> None:
    assert run([finding("D1", unclear=True)])["D1"].route == "analyst"
    got = run([finding("D1", unclear=True)], settings={"hold_unclear": False})
    assert got["D1"].route == "auto_filed"


def test_the_limit_comes_from_meta_not_from_code() -> None:
    low = {"params": {"auto_file_limit_inr": 500}}
    assert run([finding("D1", amount=1000.0)], meta=low)["D1"].route == "analyst"
    high = {"params": {"auto_file_limit_inr": 5_000_000}}
    assert (
        run([finding("D1", amount=4_000_000.0)], meta=high)["D1"].route == "auto_filed"
    )


def test_a_missing_limit_fails_loudly_unless_a_fallback_is_set() -> None:
    with pytest.raises(ValueError, match="no filing limit"):
        run([finding("D1")], meta={})
    got = run([finding("D1")], meta={}, settings={"fallback_limit_inr": 2000.0})
    assert got["D1"].route == "auto_filed"


def test_the_record_carries_the_deduction_fields() -> None:
    r = run([finding("D1", deciding_file="A001_amend_1", calculation="x")])["D1"]
    assert (r.retailer_id, r.month, r.date) == ("R01", "2026-03", DAY)
    assert r.deciding_file == "A001_amend_1" and r.evidence[0].id == "D1"
