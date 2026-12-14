from __future__ import annotations

import datetime as dt
from typing import Any

from contract.block import make_context
from contract.store import Store

from .block import ApplyFindingRules, ApplyFindingRulesInput, Finding

D = dt.date
JAN1, JUN30 = D(2026, 1, 1), D(2026, 6, 30)
APR10, MAR1 = D(2026, 4, 10), D(2026, 3, 1)


def agreement(
    aid: str = "A001",
    *,
    stores: list[str] | None = None,
    fee: float = 100000.0,
    start: dt.date = JAN1,
    end: dt.date = JUN30,
    threshold: float = 50.0,
    needs_review: bool = False,
) -> dict[str, Any]:
    return {
        "agreement_id": aid,
        "retailer_id": "R01",
        "start": start,
        "end": end,
        "stores": stores or ["S001", "S002", "S003", "S004"],
        "monthly_fee": fee,
        "threshold_pct": threshold,
        "source_file": {
            "start": aid,
            "end": f"{aid}_amend_1",
            "monthly_fee": aid,
            "stores": aid,
        },
        "quotes": {
            "end": "ends in June",
            "monthly_fee": "Fee: 100000",
            "stores": "stores S001..",
        },
        "needs_review": needs_review,
        "review_why": "an amendment could not be read" if needs_review else "",
    }


def deduction(
    did: str = "D0001",
    *,
    amount: float = 90000.0,
    date: dt.date = APR10,
    period: dt.date = MAR1,
    cited: str = "S001",
) -> dict[str, Any]:
    return {
        "deduction_id": did,
        "retailer_id": "R01",
        "date": date,
        "period_start": period,
        "amount": amount,
        "stores_cited": cited,
    }


def kpi_rows(
    aid: str = "A001",
    month: str = "2026-03",
    complying: int = 4,
    visited: int = 4,
    **extra: Any,
) -> list[dict[str, Any]]:
    """Store rows for stores S001..S004: the first `visited` have visits, the first `complying` comply."""
    rows = []
    for i, store in enumerate(["S001", "S002", "S003", "S004"]):
        has = i < visited
        rows.append(
            {
                "agreement_id": aid,
                "month": month,
                "store_id": store,
                "visits": 1 if has else 0,
                "mechanic_shown": 1 if i < complying else 0,
                "out_of_stock": 0,
                "complies": i < complying,
                "visit_ids": f"V{store[1:]}" if has else "",
                "override_visit_ids": "",
                "note_quote": None,
                "note_unclear": False,
            }
        )
    rows[0].update(extra)
    return rows


def run(
    deductions: list[dict[str, Any]],
    *,
    agreements: list[dict[str, Any]] | None = None,
    matches: dict[str, list[str]] | None = None,
    kpis: list[dict[str, Any]] | None = None,
    **inputs: Any,
) -> dict[str, Finding]:
    store = Store()
    store.write("clean.deductions", deductions)
    store.write("kpi.store_month_compliance", kpis if kpis is not None else kpi_rows())
    agreements = agreements or [agreement()]
    default = [a["agreement_id"] for a in agreements][:1]
    match_rows = [
        {
            "deduction_id": d["deduction_id"],
            "retailer_id": "R01",
            "agreement_ids": (matches or {}).get(d["deduction_id"], default),
            "method": "named_id",
        }
        for d in deductions
    ]
    payload = ApplyFindingRulesInput.model_validate(
        {"matches": match_rows, "agreements": agreements, **inputs}
    )
    out = ApplyFindingRules().run(payload, make_context(store=store)).output
    return {f.deduction_id: f for f in out.findings}


def test_valid_has_no_reason_and_no_amount() -> None:
    f = run([deduction()])["D0001"]
    assert (f.finding, f.reason, f.disputable_amount, f.deciding_rule) == (
        "valid",
        "",
        0.0,
        None,
    )
    assert f.exception is None and not f.unclear


def test_rule_1_no_agreement() -> None:
    f = run([deduction()], matches={"D0001": []})["D0001"]
    assert (f.finding, f.reason, f.disputable_amount, f.deciding_rule) == (
        "no_agreement",
        "",
        0.0,
        1,
    )
    assert f.exception == "NO_AGREEMENT"


def test_rule_2_the_later_of_two_equal_deductions_is_the_duplicate() -> None:
    rows = [
        deduction("D0002", date=D(2026, 4, 10)),
        deduction("D0001", date=D(2026, 4, 12)),  # lower id but later date
    ]
    got = run(rows)
    assert got["D0002"].finding == "valid"
    assert (
        got["D0001"].reason == "duplicate" and got["D0001"].disputable_amount == 90000.0
    )
    assert {e.id for e in got["D0001"].evidence} >= {"D0002", "A001"}


def test_a_tie_on_date_goes_to_the_lower_id() -> None:
    got = run([deduction("D0002"), deduction("D0001")])
    assert got["D0001"].finding == "valid" and got["D0002"].reason == "duplicate"


def test_rule_3_outside_dates_cites_the_file_that_set_the_end() -> None:
    f = run([deduction(period=D(2026, 8, 1))], kpis=kpi_rows(month="2026-08"))["D0001"]
    assert (f.finding, f.reason, f.deciding_rule) == ("invalid", "outside_dates", 3)
    assert f.deciding_file == "A001_amend_1"
    assert any(e.id == "A001_amend_1" and e.quote == "ends in June" for e in f.evidence)
    assert f.disputable_amount == 90000.0


def test_rule_4_wrong_stores_cites_the_stores_file_and_the_store() -> None:
    f = run([deduction(cited="S001|S999")])["D0001"]
    assert (f.finding, f.reason, f.deciding_rule) == ("invalid", "wrong_stores", 4)
    assert ("stores", "S999") in {(e.source, e.id) for e in f.evidence}


def test_rule_5_fewer_than_half_the_stores_visited_is_insufficient_evidence() -> None:
    f = run([deduction()], kpis=kpi_rows(visited=1, complying=1))["D0001"]
    assert (f.finding, f.reason, f.disputable_amount, f.deciding_rule) == (
        "insufficient_evidence",
        "",
        0.0,
        5,
    )
    assert f.exception == "INSUFFICIENT_EVIDENCE"
    f = run([deduction()], kpis=kpi_rows(visited=2, complying=2))["D0001"]
    assert f.finding == "valid"  # exactly half visited is enough


def test_rule_6_below_compliance_cites_a_visit_to_a_failing_store() -> None:
    f = run([deduction()], kpis=kpi_rows(visited=4, complying=1))["D0001"]
    assert (f.finding, f.reason, f.deciding_rule) == ("invalid", "below_compliance", 6)
    assert ("visits", "V002") in {(e.source, e.id) for e in f.evidence}
    assert "1 of 4 stores comply" in f.calculation


def test_compliance_exactly_on_the_threshold_passes() -> None:
    f = run([deduction()], kpis=kpi_rows(visited=4, complying=2))["D0001"]
    assert f.finding == "valid"  # 50% is not below 50%


def test_rule_7_over_fee_is_partial_with_decimal_money() -> None:
    f = run([deduction(amount=250000.0)], agreements=[agreement(fee=180000.0)])["D0001"]
    assert (f.finding, f.reason, f.deciding_rule) == ("partial", "over_fee", 7)
    assert f.disputable_amount == 70000.0
    assert f.calculation == "250000.00 - 180000.00 = 70000.00"
    f = run([deduction(amount=100000.01)])["D0001"]
    assert f.disputable_amount == 0.01  # no float drift


def test_the_first_rule_that_applies_decides() -> None:
    bad_everything = deduction(
        amount=900000.0, period=D(2026, 8, 1), cited="S999"
    )  # outside dates, wrong stores, over fee
    f = run([bad_everything], kpis=kpi_rows(month="2026-08", visited=0, complying=0))[
        "D0001"
    ]
    assert f.reason == "outside_dates"
    f = run([deduction(amount=900000.0, cited="S999")])["D0001"]
    assert f.reason == "wrong_stores"  # beats over fee
    f = run([deduction(amount=900000.0)], kpis=kpi_rows(visited=1, complying=0))[
        "D0001"
    ]
    assert f.finding == "insufficient_evidence"  # rule 5 beats 6 and 7
    f = run([deduction(amount=900000.0)], kpis=kpi_rows(visited=4, complying=0))[
        "D0001"
    ]
    assert f.reason == "below_compliance"  # rule 6 beats 7


def test_duplicate_beats_every_other_rule() -> None:
    rows = [
        deduction("D0001", date=D(2026, 8, 20), period=D(2026, 8, 1)),
        deduction(
            "D0002", date=D(2026, 8, 21), period=D(2026, 8, 1)
        ),  # also outside dates
    ]
    got = run(rows, kpis=kpi_rows(month="2026-08"))
    assert got["D0001"].reason == "outside_dates" and got["D0002"].reason == "duplicate"


def test_two_agreements_fees_are_summed_and_stores_combined() -> None:
    first = agreement("A001", stores=["S001", "S002", "S003", "S004"], fee=100000.0)
    second = agreement("A002", stores=["S005", "S006", "S007", "S008"], fee=50000.0)
    rows = kpi_rows("A001") + [
        {**r, "agreement_id": "A002", "store_id": f"S00{i + 5}"}
        for i, r in enumerate(kpi_rows("A001"))
    ]
    both = {"D0001": ["A001", "A002"]}
    ok = run(
        [deduction(amount=150000.0, cited="S001|S005")],
        agreements=[first, second],
        matches=both,
        kpis=rows,
    )
    assert ok["D0001"].finding == "valid"  # stores combined, fee 150000 not exceeded
    over = run(
        [deduction(amount=200000.0, cited="S001|S005")],
        agreements=[first, second],
        matches=both,
        kpis=rows,
    )
    f = over["D0001"]
    assert f.reason == "over_fee" and f.disputable_amount == 50000.0
    assert sorted(
        e.id
        for e in f.evidence
        if e.source == "agreements" and e.quote == "Fee: 100000"
    ) == ["A001", "A002"]
    weak = [
        {**r, "complies": False} if r["agreement_id"] == "A002" else r for r in rows
    ]
    f = run(
        [deduction(cited="S001|S005")],
        agreements=[first, second],
        matches=both,
        kpis=weak,
    )["D0001"]
    assert f.reason == "below_compliance"  # the rule fails if it fails for either


def test_a_store_override_from_the_agent_changes_compliance() -> None:
    override = {
        "agreement_id": "A001",
        "month": "2026-03",
        "store_id": "S002",
        "complies": True,
        "why": "the note was about another store",
        "evidence": [],
    }
    base = kpi_rows(visited=4, complying=1)
    assert run([deduction()], kpis=base)["D0001"].reason == "below_compliance"
    got = run(
        [deduction()],
        kpis=base,
        store_overrides=[
            override | {"store_id": "S002"},
            override | {"store_id": "S003"},
        ],
    )
    assert got["D0001"].finding == "valid"


def test_an_unclear_match_is_unclear_and_goes_to_the_analyst() -> None:
    store = Store()
    store.write("clean.deductions", [deduction()])
    store.write("kpi.store_month_compliance", kpi_rows())
    payload = ApplyFindingRulesInput.model_validate(
        {
            "matches": [
                {
                    "deduction_id": "D0001",
                    "retailer_id": "R01",
                    "agreement_ids": [],
                    "method": "none",
                    "unclear": True,
                    "candidates": ["A009"],
                }
            ],
            "agreements": [agreement()],
        }
    )
    out = ApplyFindingRules().run(payload, make_context(store=store)).output
    f = out.findings[0]
    assert f.unclear and f.exception == "MATCH_UNCLEAR" and f.finding == "no_agreement"
    assert out.unclear == 1


def test_an_unclear_note_that_could_fail_the_store_makes_the_finding_unclear() -> None:
    kpis = kpi_rows(
        visited=4, complying=2, note_unclear=True
    )  # S001 complies, doubtful
    f = run([deduction()], kpis=kpis)["D0001"]
    assert f.finding == "valid" and f.unclear and "unclear note" in f.unclear_why
    assert not run([deduction()], kpis=kpis, resolved=["D0001"])["D0001"].unclear


def test_terms_that_need_review_go_to_the_analyst_and_the_agent_cannot_clear_it() -> (
    None
):
    f = run(
        [deduction()],
        agreements=[agreement(needs_review=True)],
        handoffs=[
            {"deduction_id": "D0001", "exception": "AGENT_UNDECIDED", "why": "x"}
        ],
    )["D0001"]
    assert f.exception == "TERMS_NEEDS_REVIEW"
    assert "could not be read" in f.unclear_why or f.finding == "valid"


def test_a_handoff_keeps_the_rule_finding_and_sets_its_exception() -> None:
    f = run(
        [deduction(amount=250000.0)],
        handoffs=[{"deduction_id": "D0001", "exception": "AGENT_CAP", "why": "cap"}],
    )["D0001"]
    assert (f.finding, f.reason, f.disputable_amount) == (
        "partial",
        "over_fee",
        150000.0,
    )
    assert f.exception == "AGENT_CAP" and f.decided_by == "rules"


def _picked(method: str, ids: list[str], candidates: list[str]) -> dict[str, Any]:
    return {
        "deduction_id": "D0001",
        "retailer_id": "R01",
        "agreement_ids": ids,
        "method": method,
        "candidates": candidates,
    }


def _run_matches(
    rows: list[dict[str, Any]], match_rows: list[dict[str, Any]], **settings: Any
) -> dict[str, Finding]:
    store = Store()
    store.write("clean.deductions", rows)
    store.write("kpi.store_month_compliance", kpi_rows())
    payload = ApplyFindingRulesInput.model_validate(
        {"matches": match_rows, "agreements": [agreement()]}
    )
    out = ApplyFindingRules().run(payload, make_context(store=store, settings=settings))
    return {f.deduction_id: f for f in out.output.findings}


def test_a_model_pick_among_several_candidates_is_held_for_a_person() -> None:
    got = _run_matches(
        [deduction(cited="S001|S999")], [_picked("model", ["A001"], ["A001", "A002"])]
    )["D0001"]
    assert got.reason == "wrong_stores"  # the finding is kept
    assert got.exception == "MATCH_UNCLEAR" and "2 candidates" in got.unclear_why


def test_a_single_candidate_model_pick_is_not_held() -> None:
    got = _run_matches(
        [deduction(cited="S001|S999")], [_picked("model", ["A001"], ["A001"])]
    )["D0001"]
    assert got.exception is None


def test_a_pick_that_keeps_every_candidate_is_not_held() -> None:
    got = _run_matches([deduction()], [_picked("agent", ["A001"], ["A001"])])["D0001"]
    assert got.exception is None


def test_a_duplicate_of_an_ambiguous_model_pick_is_held_too() -> None:
    rows = [
        deduction("D0001", date=D(2026, 4, 10)),
        deduction("D0002", date=D(2026, 4, 12)),
    ]
    match_rows = [
        _picked("model", ["A001"], ["A001", "A002"]),
        {**_picked("named_id", ["A001"], []), "deduction_id": "D0002"},
    ]
    got = _run_matches(rows, match_rows)
    assert (
        got["D0002"].reason == "duplicate" and got["D0002"].exception == "MATCH_UNCLEAR"
    )
    assert "earlier deduction" in got["D0002"].unclear_why


def test_the_hold_follows_its_setting() -> None:
    got = _run_matches(
        [deduction(cited="S001|S999")],
        [_picked("model", ["A001"], ["A001", "A002"])],
        hold_ambiguous_model_matches=False,
    )["D0001"]
    assert got.exception is None
