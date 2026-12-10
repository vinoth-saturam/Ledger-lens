from __future__ import annotations

import datetime as dt
from typing import Any

from contract.block import make_context
from contract.store import Store

from .block import Forecast, ForecastRecovery, ForecastRecoveryInput

D = dt.date


def terms(**kw: Any) -> dict[str, Any]:
    return {
        "agreement_id": "A001",
        "retailer_id": "R01",
        "start": D(2026, 1, 1),
        "end": D(2026, 2, 28),
        "stores": ["S001", "S002"],
        "monthly_fee": 100000.0,
        "threshold_pct": 60.0,
    } | kw


def record(did: str = "D0001", **kw: Any) -> dict[str, Any]:
    return {
        "deduction_id": did,
        "retailer_id": "R01",
        "month": "2026-03",
        "date": D(2026, 4, 10),
        "agreement_ids": ["A001"],
        "finding": "invalid",
        "reason": "outside_dates",
        "disputable_amount": 250000.0,
        "route": "analyst",
        "exception": "OVER_LIMIT",
        "deciding_file": "A001_amend_1",
        "evidence": [{"source": "deductions", "id": did}],
    } | kw


def run(
    records: list[dict[str, Any]],
    ded_amount: float = 250000.0,
    compliance: bool = False,
) -> dict[str, Forecast]:
    store = Store()
    store.write(
        "clean.deductions",
        [
            {
                "deduction_id": r["deduction_id"],
                "amount": ded_amount,
                "period_start": D(2026, 3, 1),
            }
            for r in records
        ],
    )
    if compliance:
        store.write(
            "kpi.agreement_month_compliance",
            [
                {
                    "agreement_id": "A001",
                    "month": "2026-03",
                    "stores_in_scope": 6,
                    "stores_visited": 2,
                    "stores_complying": 1,
                    "threshold_pct": 60.0,
                }
            ],
        )
    payload = ForecastRecoveryInput.model_validate(
        {"records": records, "agreements": [terms()]}
    )
    out = ForecastRecovery().run(payload, make_context(store=store)).output
    return {f.deduction_id: f for f in out.forecasts}


def test_an_over_limit_case_is_forecast_in_full_with_its_reason() -> None:
    f = run([record()])["D0001"]
    assert f.likely_reason == "outside_dates" and f.confidence == "high"
    assert (
        f.likely_amount == f.range_high == f.range_low == f.expected_amount == 250000.0
    )
    assert (
        "A001_amend_1 sets the agreement's dates to 2026-01-01 to 2026-02-28" in f.why
    )
    assert "outside them" in f.why and "analyst files it" in f.next_step


def test_only_cases_going_to_the_analyst_are_forecast() -> None:
    out = run(
        [
            record(),
            record("D0002", route="auto_filed", exception=None),
            record(
                "D0003",
                route="none",
                finding="valid",
                reason="",
                disputable_amount=0.0,
                exception=None,
            ),
        ]
    )
    assert list(out) == ["D0001"]


def test_a_duplicate_names_the_earlier_deduction() -> None:
    r = record(
        reason="duplicate",
        deciding_file=None,
        evidence=[
            {"source": "deductions", "id": "D0001"},
            {"source": "deductions", "id": "D0000"},
        ],
    )
    assert "Repeats D0000" in run([r])["D0001"].why


def test_a_case_the_agent_could_not_settle_is_medium_and_discounted() -> None:
    f = run(
        [
            record(
                exception="AGENT_UNDECIDED",
                reason="wrong_stores",
                deciding_file="A001",
                evidence=[
                    {"source": "deductions", "id": "D0001"},
                    {"source": "stores", "id": "S009"},
                ],
            )
        ]
    )["D0001"]
    assert f.confidence == "medium" and f.range_low == 0.0
    assert f.expected_amount == 187500.0  # 250000 x 0.75
    assert "S009 is not in the agreement" in f.why


def test_a_failed_check_is_low_confidence() -> None:
    f = run([record(exception="EVIDENCE_CHECK_FAILED")])["D0001"]
    assert f.confidence == "low" and f.expected_amount == 100000.0  # x 0.4


def test_thin_evidence_uses_the_stores_that_were_visited() -> None:
    r = record(
        finding="insufficient_evidence",
        reason="",
        disputable_amount=0.0,
        exception="INSUFFICIENT_EVIDENCE",
        deciding_file=None,
    )
    f = run([r], ded_amount=90000.0, compliance=True)["D0001"]
    assert f.likely_reason == "below_compliance" and f.range_high == 90000.0
    assert f.expected_amount == 36000.0 and f.confidence == "low"
    assert "Only 2 of 6 stores were visited" in f.why and "visit reports" in f.next_step


def test_no_agreement_expects_little_and_points_to_a_nearby_agreement() -> None:
    r = record(
        finding="no_agreement",
        reason="",
        disputable_amount=0.0,
        agreement_ids=[],
        exception="NO_AGREEMENT",
        deciding_file=None,
    )
    f = run([r], ded_amount=80000.0)["D0001"]
    assert (
        f.likely_amount == 0.0
        and f.range_high == 80000.0
        and f.expected_amount == 32000.0
    )
    assert f.likely_reason == "no_agreement" and "no agreement" in f.why.lower()


def test_it_changes_nothing_and_adds_up() -> None:
    store = Store()
    store.write(
        "clean.deductions",
        [{"deduction_id": "D0001", "amount": 250000.0, "period_start": D(2026, 3, 1)}],
    )
    payload = ForecastRecoveryInput.model_validate(
        {"records": [record()], "agreements": [terms()]}
    )
    out = ForecastRecovery().run(payload, make_context(store=store)).output
    assert (
        out.held == 1
        and out.likely_total == 250000.0
        and out.expected_total == 250000.0
    )


def test_it_writes_the_forecast_as_a_kpi_table_for_reports_and_kpis() -> None:
    store = Store()
    store.write(
        "clean.deductions",
        [{"deduction_id": "D0001", "amount": 250000.0, "period_start": D(2026, 3, 1)}],
    )
    payload = ForecastRecoveryInput.model_validate(
        {"records": [record()], "agreements": [terms()]}
    )
    ForecastRecovery().run(payload, make_context(store=store))
    rows = store.query("SELECT * FROM kpi.recovery_forecast")
    assert len(rows) == 1
    assert rows[0]["retailer_id"] == "R01" and rows[0]["expected_amount"] == 250000.0
    assert rows[0]["held_because"] == "OVER_LIMIT" and rows[0]["confidence"] == "high"
