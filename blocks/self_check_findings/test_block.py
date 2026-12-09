from __future__ import annotations

import datetime as dt
from typing import Any

from contract.block import make_context
from contract.store import Store

from .block import Finding, SelfCheckFindings, SelfCheckFindingsInput

D = dt.date


def agreement(**kw: Any) -> dict[str, Any]:
    return {
        "agreement_id": "A001",
        "start": D(2026, 1, 1),
        "end": D(2026, 6, 30),
        "stores": ["S001", "S002"],
        "monthly_fee": 100000.0,
        "threshold_pct": 60.0,
    } | kw


def ded(did: str = "D0001", **kw: Any) -> dict[str, Any]:
    return {
        "deduction_id": did,
        "date": D(2026, 4, 10),
        "period_start": D(2026, 3, 1),
        "amount": 150000.0,
        "stores_cited": "S001",
    } | kw


def finding(**kw: Any) -> dict[str, Any]:
    return {
        "deduction_id": "D0001",
        "agreement_ids": ["A001"],
        "finding": "partial",
        "reason": "over_fee",
        "disputable_amount": 50000.0,
        "evidence": [{"source": "deductions", "id": "D0001"}],
    } | kw


def compliance(
    s1: bool = True, s2: bool = True, v1: int = 3, v2: int = 3
) -> list[dict[str, Any]]:
    return [
        {
            "agreement_id": "A001",
            "month": "2026-03",
            "store_id": "S001",
            "visits": v1,
            "complies": s1,
        },
        {
            "agreement_id": "A001",
            "month": "2026-03",
            "store_id": "S002",
            "visits": v2,
            "complies": s2,
        },
    ]


def run(
    findings: list[dict[str, Any]],
    deductions: list[dict[str, Any]] | None = None,
    rows: list[dict[str, Any]] | None = None,
    **settings: Any,
) -> dict[str, Finding]:
    store = Store()
    store.write("clean.deductions", deductions or [ded()])
    store.write("kpi.store_month_compliance", rows or compliance())
    payload = SelfCheckFindingsInput.model_validate(
        {"findings": findings, "agreements": [agreement()]}
    )
    out = (
        SelfCheckFindings()
        .run(payload, make_context(store=store, settings=settings))
        .output
    )
    return {f.deduction_id: f for f in out.findings}


def test_a_correct_partial_finding_passes() -> None:
    f = run([finding()])["D0001"]
    assert f.exception is None and f.evidence_problems == []


def test_a_wrong_amount_is_held() -> None:
    f = run([finding(disputable_amount=150000.0)])["D0001"]
    assert f.exception == "EVIDENCE_CHECK_FAILED"
    assert "expected amount 50000.00" in f.evidence_problems[0]


def test_a_wrong_reason_is_held() -> None:
    f = run(
        [finding(finding="invalid", reason="wrong_stores", disputable_amount=150000.0)]
    )["D0001"]
    assert f.exception == "EVIDENCE_CHECK_FAILED"


def test_a_finding_that_skips_an_earlier_rule_is_held() -> None:
    """Over fee is rule 7, but this period is outside the agreement's dates (rule 3)."""
    rows = [ded(period_start=D(2026, 8, 1))]
    f = run([finding()], deductions=rows)["D0001"]
    assert f.exception == "EVIDENCE_CHECK_FAILED"
    assert "outside_dates" in f.evidence_problems[0]


def test_below_compliance_is_rederived_from_the_table() -> None:
    bad = finding(
        finding="invalid", reason="below_compliance", disputable_amount=150000.0
    )
    assert run([bad], rows=compliance(s1=False, s2=False))["D0001"].exception is None
    assert (
        run([bad], rows=compliance(s1=True, s2=True))["D0001"].exception
        == "EVIDENCE_CHECK_FAILED"
    )


def test_too_few_visits_means_insufficient_evidence_not_a_filing() -> None:
    bad = finding(
        finding="invalid", reason="below_compliance", disputable_amount=150000.0
    )
    f = run([bad], rows=compliance(False, False, v1=0, v2=0))["D0001"]
    assert f.exception == "EVIDENCE_CHECK_FAILED"
    assert "insufficient_evidence" in f.evidence_problems[0]


def test_a_later_equal_deduction_must_be_the_duplicate() -> None:
    first = ded("D0001", date=D(2026, 4, 1), amount=90000.0)
    second = ded("D0002", date=D(2026, 4, 2), amount=90000.0)
    ok = finding(
        deduction_id="D0002",
        finding="invalid",
        reason="duplicate",
        disputable_amount=90000.0,
    )
    v = finding(deduction_id="D0001", finding="valid", reason="", disputable_amount=0.0)
    assert run([v, ok], deductions=[first, second])["D0002"].exception is None
    # The same finding put on the earlier deduction is wrong
    wrong = finding(
        deduction_id="D0001",
        finding="invalid",
        reason="duplicate",
        disputable_amount=90000.0,
    )
    v2 = finding(
        deduction_id="D0002", finding="valid", reason="", disputable_amount=0.0
    )
    assert (
        run([wrong, v2], deductions=[first, second])["D0001"].exception
        == "EVIDENCE_CHECK_FAILED"
    )


def test_it_never_touches_valid_or_analyst_findings() -> None:
    valid = finding(finding="valid", reason="", disputable_amount=0.0)
    none = finding(
        deduction_id="D0003",
        agreement_ids=[],
        finding="no_agreement",
        reason="",
        disputable_amount=0.0,
    )
    out = run([valid, none], deductions=[ded(), ded("D0003")])
    assert all(f.exception is None for f in out.values())


def test_an_agent_decided_compliance_case_is_not_second_guessed_by_the_table() -> None:
    f = finding(
        finding="invalid",
        reason="below_compliance",
        disputable_amount=150000.0,
        decided_by="agent",
    )
    assert run([f], rows=compliance(True, True))["D0001"].exception is None


def test_it_can_be_turned_off() -> None:
    f = run([finding(disputable_amount=1.0)], enabled=False)["D0001"]
    assert f.exception is None
