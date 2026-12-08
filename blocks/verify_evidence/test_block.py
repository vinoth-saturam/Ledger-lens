from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

from contract.block import make_context
from contract.store import Store

from .block import Finding, VerifyEvidence, VerifyEvidenceInput

D = dt.date
APR10, MAR1, JAN1, JUN30 = D(2026, 4, 10), D(2026, 3, 1), D(2026, 1, 1), D(2026, 6, 30)
BASE = "# Promotion agreement A001\n\nStart date: 1 January 2026. Fee: 100000 per month. Stores: S001, S002.\n"
AMEND = "# Amendment 1 to A001\n\nThe agreement now ends on 30 June 2026.\n"


def agreement() -> dict[str, Any]:
    return {
        "agreement_id": "A001",
        "start": JAN1,
        "end": JUN30,
        "stores": ["S001", "S002"],
        "monthly_fee": 100000.0,
        "source_file": {
            "start": "A001",
            "end": "A001_amend_1",
            "monthly_fee": "A001",
            "stores": "A001",
        },
    }


def ded(did: str = "D0001", **kw: Any) -> dict[str, Any]:
    row = {
        "deduction_id": did,
        "retailer_id": "R01",
        "date": APR10,
        "period_start": MAR1,
        "amount": 90000.0,
        "stores_cited": "S001",
        "reference_text": "co-op fee A001",
    }
    return row | kw


def finding(**kw: Any) -> dict[str, Any]:
    base = {
        "deduction_id": "D0001",
        "agreement_ids": ["A001"],
        "finding": "valid",
        "reason": "",
        "disputable_amount": 0.0,
        "evidence": [
            {"source": "deductions", "id": "D0001"},
            {"source": "agreements", "id": "A001"},
        ],
    }
    return base | kw


def run(
    findings: list[dict[str, Any]],
    tmp_path: Path,
    *,
    deductions: list[dict[str, Any]] | None = None,
    compliance: bool = False,
    **settings: Any,
) -> dict[str, Finding]:
    folder = tmp_path / "agreements"
    folder.mkdir(exist_ok=True)
    (folder / "A001.md").write_text(BASE, encoding="utf-8")
    (folder / "A001_amend_1.md").write_text(AMEND, encoding="utf-8")
    store = Store()
    store.load_dir(tmp_path)
    store.write("clean.deductions", deductions or [ded()])
    store.write("clean.stores", [{"store_id": "S001"}, {"store_id": "S002"}])
    store.write(
        "clean.visits",
        [
            {
                "visit_id": "V1",
                "store_id": "S001",
                "month": "2026-03",
                "rep_notes": "no end-cap set up",
            },
            {
                "visit_id": "V2",
                "store_id": "S002",
                "month": "2026-03",
                "rep_notes": None,
            },
        ],
    )
    if compliance:
        store.write(
            "kpi.store_month_compliance",
            [
                {
                    "agreement_id": "A001",
                    "month": "2026-03",
                    "store_id": "S001",
                    "complies": False,
                },
                {
                    "agreement_id": "A001",
                    "month": "2026-03",
                    "store_id": "S002",
                    "complies": True,
                },
            ],
        )
    payload = VerifyEvidenceInput.model_validate(
        {"findings": findings, "agreements": [agreement()]}
    )
    out = (
        VerifyEvidence()
        .run(payload, make_context(store=store, settings=settings))
        .output
    )
    return {f.deduction_id: f for f in out.findings}


def test_a_well_cited_valid_finding_passes_unchanged(tmp_path: Path) -> None:
    f = run([finding()], tmp_path)["D0001"]
    assert f.exception is None and f.evidence_problems == []


def test_a_missing_id_fails(tmp_path: Path) -> None:
    ev = finding()["evidence"] + [{"source": "visits", "id": "V999"}]
    f = run([finding(evidence=ev)], tmp_path)["D0001"]
    assert f.exception == "EVIDENCE_CHECK_FAILED"
    assert "V999 does not exist" in f.evidence_problems[0]


def test_a_matched_agreement_that_is_not_cited_fails(tmp_path: Path) -> None:
    f = run([finding(evidence=[{"source": "deductions", "id": "D0001"}])], tmp_path)[
        "D0001"
    ]
    assert (
        f.exception == "EVIDENCE_CHECK_FAILED" and "not cited" in f.evidence_problems[0]
    )
    f = run([finding(evidence=[{"source": "agreements", "id": "A001"}])], tmp_path)[
        "D0001"
    ]
    assert "deduction row itself" in f.evidence_problems[0]


def test_a_quote_that_is_not_in_the_cited_text_fails(tmp_path: Path) -> None:
    ev = finding()["evidence"]
    ev[1] = {"source": "agreements", "id": "A001", "quote": "Fee: 999999 per month."}
    assert (
        run([finding(evidence=ev)], tmp_path)["D0001"].exception
        == "EVIDENCE_CHECK_FAILED"
    )
    ev[1] = {"source": "agreements", "id": "A001", "quote": "Fee:  100000 per   month."}
    assert (
        run([finding(evidence=ev)], tmp_path)["D0001"].exception is None
    )  # spacing only


def over_dates(deciding: str, cited: str = "A001_amend_1") -> dict[str, Any]:
    return finding(
        finding="invalid",
        reason="outside_dates",
        disputable_amount=90000.0,
        deciding_rule=3,
        deciding_file=deciding,
        evidence=[
            {"source": "deductions", "id": "D0001"},
            {"source": "agreements", "id": "A001"},
            {"source": "agreements", "id": cited},
        ],
    )


def test_outside_dates_must_cite_the_file_that_set_the_deciding_date(
    tmp_path: Path,
) -> None:
    late = ded(period_start=D(2026, 8, 1))
    ok = run([over_dates("A001_amend_1")], tmp_path, deductions=[late])["D0001"]
    assert ok.exception is None, ok.evidence_problems
    wrong = run([over_dates("A001", cited="A001")], tmp_path, deductions=[late])[
        "D0001"
    ]
    assert wrong.exception == "EVIDENCE_CHECK_FAILED"
    assert any("A001_amend_1 is not cited" in p for p in wrong.evidence_problems)
    assert any("not the file that set the term" in p for p in wrong.evidence_problems)


def test_outside_dates_that_is_not_outside_fails(tmp_path: Path) -> None:
    f = run([over_dates("A001_amend_1")], tmp_path)["D0001"]  # March is inside Jan-Jun
    assert f.exception == "EVIDENCE_CHECK_FAILED"


def below(visit: str | None) -> dict[str, Any]:
    ev: list[dict[str, Any]] = [
        {"source": "deductions", "id": "D0001"},
        {"source": "agreements", "id": "A001"},
    ]
    if visit:
        ev.append(
            {
                "source": "visits",
                "id": visit,
                "quote": "no end-cap set up" if visit == "V1" else None,
            }
        )
    return finding(
        finding="invalid",
        reason="below_compliance",
        disputable_amount=90000.0,
        deciding_rule=6,
        evidence=ev,
    )


def test_below_compliance_needs_a_visit_to_a_failing_store(tmp_path: Path) -> None:
    assert run([below("V1")], tmp_path, compliance=True)["D0001"].exception is None
    none = run([below(None)], tmp_path, compliance=True)["D0001"]
    assert none.exception == "EVIDENCE_CHECK_FAILED"
    complying = run([below("V2")], tmp_path, compliance=True)["D0001"]  # S002 complies
    assert complying.exception == "EVIDENCE_CHECK_FAILED"


def test_a_duplicate_must_cite_an_earlier_deduction_with_the_same_period(
    tmp_path: Path,
) -> None:
    rows = [ded("D0001"), ded("D0002", date=D(2026, 4, 12))]

    def dup(cited: str) -> dict[str, Any]:
        return finding(
            deduction_id="D0002",
            finding="invalid",
            reason="duplicate",
            disputable_amount=90000.0,
            deciding_rule=2,
            evidence=[
                {"source": "deductions", "id": "D0002"},
                {"source": "agreements", "id": "A001"},
                {"source": "deductions", "id": cited},
            ],
        )

    assert run([dup("D0001")], tmp_path, deductions=rows)["D0002"].exception is None
    assert (
        run([dup("D0002")], tmp_path, deductions=rows)["D0002"].exception
        == "EVIDENCE_CHECK_FAILED"
    )


def test_the_amount_must_add_up(tmp_path: Path) -> None:
    over = ded(amount=250000.0)
    good = finding(
        finding="partial",
        reason="over_fee",
        disputable_amount=150000.0,
        deciding_rule=7,
        deciding_file="A001",
    )
    assert run([good], tmp_path, deductions=[over])["D0001"].exception is None
    bad = good | {"disputable_amount": 100000.0}
    assert (
        run([bad], tmp_path, deductions=[over])["D0001"].exception
        == "EVIDENCE_CHECK_FAILED"
    )


def test_a_failure_only_adds_an_exception_and_never_changes_finding_or_amount(
    tmp_path: Path,
) -> None:
    bad = below(None)
    f = run([bad], tmp_path, compliance=True)["D0001"]
    assert (f.finding, f.reason, f.disputable_amount) == (
        "invalid",
        "below_compliance",
        90000.0,
    )
    assert f.exception == "EVIDENCE_CHECK_FAILED"


def test_an_existing_exception_is_kept(tmp_path: Path) -> None:
    f = run(
        [below(None) | {"exception": "TERMS_NEEDS_REVIEW"}], tmp_path, compliance=True
    )["D0001"]
    assert f.exception == "TERMS_NEEDS_REVIEW" and f.evidence_problems
