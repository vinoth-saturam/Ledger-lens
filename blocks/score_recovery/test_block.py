from __future__ import annotations

import datetime as dt
from typing import Any

from contract.block import BlockContext, BlockResult, make_context
from contract.store import Store

from .block import ScoreRecovery, ScoreRecoveryInput, ScoreRecoveryOutput


def record(
    did: str,
    retailer: str = "R01",
    reason: str = "wrong_stores",
    amount: float = 100000.0,
    route: str = "analyst",
    finding: str = "invalid",
) -> dict[str, Any]:
    flagged = finding in ("invalid", "partial")
    return {
        "deduction_id": did,
        "retailer_id": retailer,
        "month": "2026-04",
        "date": dt.date(2026, 5, 3),
        "agreement_ids": ["A001"],
        "finding": finding,
        "reason": reason if flagged else "",
        "disputable_amount": amount if flagged else 0.0,
        "route": route,
    }


def run(
    records: list[dict[str, Any]],
    history: list[tuple[str, str]] | None = None,
    **settings: Any,
) -> tuple[BlockResult[ScoreRecoveryOutput], BlockContext]:
    store = Store()
    if history:
        store.load_rows(
            "raw.dispute_history",
            [{"deduction_id": d, "status": st} for d, st in history],
        )
    ctx = make_context(store=store, settings=settings)
    return ScoreRecovery().run(ScoreRecoveryInput(records=records), ctx), ctx


def past(
    prefix: str, reason: str, retailer: str, won: int, lost: int
) -> tuple[list[dict[str, Any]], list[tuple[str, str]]]:
    records = [record(f"{prefix}w{i}", retailer, reason) for i in range(won)]
    records += [record(f"{prefix}l{i}", retailer, reason) for i in range(lost)]
    history = [(f"{prefix}w{i}", "won") for i in range(won)]
    history += [(f"{prefix}l{i}", "lost") for i in range(lost)]
    return records, history


def test_with_no_history_every_case_uses_the_starting_rate_and_says_so() -> None:
    result, ctx = run([record("D1"), record("D2", amount=50000.0)])
    out = result.output
    assert [c.basis for c in out.scores] == ["prior", "prior"]
    assert [c.win_rate for c in out.scores] == [0.7, 0.7]
    assert [c.expected_amount for c in out.scores] == [70000.0, 35000.0]
    assert out.learned is False and out.outcomes_used == 0
    assert out.expected_total == 105000.0 and out.amount_total == 150000.0
    assert "starting rate" in out.scores[0].why
    assert "starting rate only" in out.summary


def test_only_open_invalid_and_partial_cases_are_scored() -> None:
    records = [
        record("D1"),
        record("D2", finding="partial", reason="over_fee"),
        record("D3", finding="valid", route="none"),
        record("D4", finding="no_agreement", route="analyst"),
        record("D5"),
    ]
    history = [("D5", "won")]  # settled: nothing left to expect
    result, _ = run(records, history)
    assert sorted(c.deduction_id for c in result.output.scores) == ["D1", "D2"]


def test_a_reason_with_enough_outcomes_is_learned_and_shrunk_towards_the_starting_rate() -> (
    None
):
    old, history = past("p", "wrong_stores", "R09", won=9, lost=1)
    result, _ = run(old + [record("D1")], history)
    [case] = [c for c in result.output.scores if c.deduction_id == "D1"]
    # (9 + 0.7 * 5) / (10 + 5) = 0.8333
    assert case.basis == "reason" and case.outcomes_seen == 10
    assert case.win_rate == 0.8333
    assert case.expected_amount == 83330.0
    assert "9 of 10" in case.why
    assert result.output.learned is True and result.output.outcomes_used == 10


def test_a_retailer_with_its_own_outcomes_is_judged_by_them() -> None:
    a, ha = past("a", "wrong_stores", "R02", won=0, lost=6)  # R02 never pays
    b, hb = past("b", "wrong_stores", "R03", won=6, lost=0)
    records = a + b + [record("D1", "R02"), record("D2", "R03"), record("D3", "R04")]
    result, _ = run(records, ha + hb)
    by = {c.deduction_id: c for c in result.output.scores}
    assert by["D1"].basis == "retailer" and by["D2"].basis == "retailer"
    assert by["D1"].win_rate < 0.4 < 0.75 < by["D2"].win_rate
    # R04 has no outcomes of its own: it gets the reason's rate (6 of 12 won, blended with 70%)
    assert by["D3"].basis == "reason" and by["D3"].outcomes_seen == 12
    assert by["D1"].why.startswith("0 of 6")
    assert {e.id for e in by["D1"].evidence} >= {"D1"}
    assert len(by["D1"].evidence) == 1 + 3  # the case and at most three past ones


def test_a_few_outcomes_are_not_enough_to_leave_the_starting_rate() -> None:
    old, history = past("p", "wrong_stores", "R09", won=0, lost=2)
    result, _ = run(old + [record("D1")], history)  # min_outcomes is 3
    [case] = [c for c in result.output.scores if c.deduction_id == "D1"]
    assert case.basis == "prior" and case.win_rate == 0.7


def test_a_reason_is_judged_only_by_its_own_outcomes() -> None:
    old, history = past("p", "duplicate", "R01", won=0, lost=10)
    result, _ = run(old + [record("D1", reason="wrong_stores")], history)
    [case] = [c for c in result.output.scores if c.deduction_id == "D1"]
    assert case.basis == "prior"
    rates = {r.reason: r for r in result.output.rates}
    assert rates["duplicate"].lost == 10 and rates["duplicate"].win_rate < 0.3
    assert rates["wrong_stores"].basis == "prior"


def test_withdrawn_and_written_off_are_neither_won_nor_lost() -> None:
    old = [record(f"p{i}") for i in range(6)]
    history = [(f"p{i}", "withdrawn" if i < 3 else "written_off") for i in range(6)]
    result, _ = run(old + [record("D1")], history)
    assert result.output.outcomes_used == 0
    assert [c.deduction_id for c in result.output.scores] == [
        "D1"
    ]  # the settled six are not open
    lenient, _ = run(
        old + [record("D1")], history, lost_statuses=["lost", "written_off"]
    )
    assert lenient.output.outcomes_used == 3


def test_history_for_deductions_not_in_this_data_set_is_ignored() -> None:
    result, _ = run([record("D1")], [("OTHER-1", "won"), ("OTHER-2", "lost")])
    assert result.output.outcomes_used == 0 and result.output.scores[0].basis == "prior"


def test_the_starting_rate_can_be_set_per_reason() -> None:
    records = [record("D1", reason="duplicate"), record("D2", reason="wrong_stores")]
    result, _ = run(records, prior_win_rate_by_reason={"duplicate": 0.95})
    by = {c.deduction_id: c.win_rate for c in result.output.scores}
    assert by == {"D1": 0.95, "D2": 0.7}


def test_held_and_filed_expectations_are_split_and_sorted_by_value() -> None:
    records = [
        record("D1", amount=100000.0, route="analyst"),
        record("D2", amount=300000.0, route="auto_filed"),
        record("D3", amount=10000.0, route="analyst"),
    ]
    result, ctx = run(records)
    out = result.output
    assert [c.deduction_id for c in out.scores] == ["D2", "D1", "D3"]
    assert (out.held_cases, out.expected_held, out.expected_filed) == (
        2,
        77000.0,
        210000.0,
    )
    rows = ctx.store.query(
        "SELECT deduction_id, expected_amount FROM kpi.recovery_scores ORDER BY deduction_id"
    )
    assert rows[0] == {"deduction_id": "D1", "expected_amount": 70000.0}


def test_no_open_cases_gives_an_empty_result_and_no_table() -> None:
    result, ctx = run([record("D1", finding="valid", route="none")])
    assert result.output.scores == [] and result.output.expected_total == 0.0
    assert "kpi.recovery_scores" not in ctx.store.tables()


def test_learned_rates_are_used_when_they_predict_past_outcomes_better() -> None:
    # Nearly every dispute is won, the starting rate says half: learning clearly does better
    old, history = past("p", "wrong_stores", "R09", won=11, lost=1)
    result, _ = run(old + [record("D1")], history, prior_win_rate=0.5)
    cal = result.output.calibration
    assert cal is not None and cal.outcomes == 12
    assert cal.learned_better and cal.used and cal.brier_learned < cal.brier_starting
    [case] = [c for c in result.output.scores if c.deduction_id == "D1"]
    assert case.basis == "reason" and case.win_rate > 0.75  # R01 has none of its own


def test_a_close_call_stays_on_the_starting_rate() -> None:
    # 10 of 12 won against a 70% starting rate: the learned rate (about 83%) is too close to 70% to
    # have predicted the settled disputes better, so the backtest keeps the starting rate
    old, history = past("p", "wrong_stores", "R09", won=10, lost=2)
    result, _ = run(old + [record("D1")], history)
    cal = result.output.calibration
    assert cal is not None and not cal.learned_better and not cal.used
    assert result.output.scores[0].basis == "prior"


def test_learned_rates_are_not_used_when_the_starting_rate_predicts_better() -> None:
    # Half won and half lost against a 50% starting rate: leaving one out always moves the learned
    # rate away from the truth for the case left out, so learning loses the backtest
    old, history = past("p", "wrong_stores", "R09", won=6, lost=6)
    result, _ = run(old + [record("D1")], history, prior_win_rate=0.5)
    cal = result.output.calibration
    assert cal is not None and not cal.learned_better and not cal.used
    [case] = [c for c in result.output.scores if c.deduction_id == "D1"]
    assert case.basis == "prior" and case.win_rate == 0.5
    assert "worse than the starting rate" in case.why
    assert result.output.learned is False
    # A person can turn the gate off and use the learned rates anyway
    forced, _ = run(
        old + [record("D1")], history, prior_win_rate=0.5, require_backtest_win=False
    )
    assert forced.output.scores[0].basis == "reason"


def test_with_too_few_outcomes_there_is_no_backtest_and_no_gate() -> None:
    old, history = past("p", "wrong_stores", "R09", won=4, lost=0)
    result, _ = run(old + [record("D1")], history)
    assert result.output.calibration is None
    assert (
        result.output.scores[-1].basis == "reason"
        or result.output.scores[0].basis == "reason"
    )


def test_the_backtest_matches_a_hand_worked_brier_score() -> None:
    # 10 outcomes, all wins, starting rate 0.5, both strengths 5. Leaving one win out, the reason's
    # rate is (9 + 2.5) / (9 + 5) = 0.82143 and the retailer's (9 of 9 won) blends it:
    # (9 + 0.82143 * 5) / (9 + 5) = 0.93622, so the error is (1 - 0.93622)^2 = 0.00407.
    # The starting rate's error is 0.25 every time.
    old, history = past("p", "wrong_stores", "R09", won=10, lost=0)
    result, _ = run(old + [record("D1")], history, prior_win_rate=0.5)
    cal = result.output.calibration
    assert cal is not None
    assert cal.brier_starting == 0.25
    assert abs(cal.brier_learned - 0.00407) < 0.0001
