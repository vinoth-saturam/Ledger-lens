from __future__ import annotations

import datetime as dt
from typing import Any

from contract.block import BlockContext, BlockResult, make_context
from contract.store import Store

from .block import (
    DetectDeductionAnomalies,
    DetectDeductionAnomaliesInput,
    DetectDeductionAnomaliesOutput,
)

MONTHS = ["2026-01", "2026-02", "2026-03", "2026-04", "2026-05"]


def record(
    did: str, month: str, retailer: str = "R01", finding: str = "valid", **kw: Any
) -> dict[str, Any]:
    flagged = finding in ("invalid", "partial")
    return {
        "deduction_id": did,
        "retailer_id": retailer,
        "month": month,
        "date": dt.date.fromisoformat(f"{month}-15"),
        "agreement_ids": ["A001"],
        "finding": finding,
        "reason": "wrong_stores" if flagged else "",
        "disputable_amount": 20000.0 if flagged else 0.0,
        "route": "auto_filed" if flagged else "none",
    } | kw


def history(
    retailer: str = "R01", per_month: int = 10, bad: int = 0
) -> list[dict[str, Any]]:
    """`per_month` deductions a month for the first four months, `bad` of them found invalid."""
    out: list[dict[str, Any]] = []
    for month in MONTHS[:4]:
        for i in range(per_month):
            out.append(
                record(
                    f"{retailer}-{month}-{i}",
                    month,
                    retailer,
                    "invalid" if i < bad else "valid",
                )
            )
    return out


def month_of(
    retailer: str, month: str, total: int, bad: int, amount: float = 20000.0
) -> list[dict[str, Any]]:
    return [
        record(
            f"{retailer}-{month}-x{i}",
            month,
            retailer,
            "invalid" if i < bad else "valid",
            disputable_amount=amount if i < bad else 0.0,
        )
        for i in range(total)
    ]


def run(
    records: list[dict[str, Any]], **settings: Any
) -> tuple[BlockResult[DetectDeductionAnomaliesOutput], BlockContext]:
    ctx = make_context(store=Store(), settings=settings)
    return DetectDeductionAnomalies().run(
        DetectDeductionAnomaliesInput(records=records), ctx
    ), ctx


def test_a_retailer_whose_invalid_share_jumps_is_flagged_with_the_numbers() -> None:
    # 1 of 10 invalid before (10%); 6 of 10 in May (60%): six times its usual
    records = history(bad=1) + month_of("R01", "2026-05", 10, 6)
    result, _ = run(records)
    [a] = result.output.anomalies
    assert (a.retailer_id, a.month, a.kind) == ("R01", "2026-05", "invalid_rate_up")
    assert (a.deductions, a.flagged) == (10, 6)
    assert a.rate_pct == 60.0 and a.baseline_rate_pct == 10.0 and a.rate_ratio == 6.0
    assert a.amount_at_stake == 120000.0
    assert a.top_reason == "wrong_stores"
    assert "6 of 10" in a.why and "wrong stores" in a.why


def test_a_retailer_that_stays_usual_is_not_flagged() -> None:
    records = history(bad=2) + month_of("R01", "2026-05", 10, 2)
    result, _ = run(records)
    assert result.output.anomalies == []
    assert "no retailer" in result.output.summary


def test_too_little_history_means_no_flag() -> None:
    # Only 5 earlier deductions: there is no usual to compare with
    records = [record(f"e{i}", "2026-04", "R01") for i in range(5)]
    records += month_of("R01", "2026-05", 10, 9)
    result, _ = run(records)
    assert result.output.anomalies == []


def test_a_few_flagged_deductions_are_not_a_flag() -> None:
    # Share jumps from 0 to 20%, but only two were flagged (min_flagged is 3)
    records = history(bad=0) + month_of("R01", "2026-05", 10, 2)
    result, _ = run(records)
    assert result.output.anomalies == []


def test_a_retailer_that_was_never_wrong_is_judged_against_the_floor() -> None:
    # Usual 0% counts as 2%: 3 of 10 (30%) is 15 times the floor
    records = history(bad=0) + month_of("R01", "2026-05", 10, 3)
    result, _ = run(records)
    [a] = result.output.anomalies
    assert a.baseline_rate_pct == 2.0 and a.rate_ratio == 15.0


def test_a_big_amount_is_flagged_even_when_the_share_is_steady() -> None:
    # The same 20% share each month, but each flagged deduction is now ten times larger
    before = history(bad=2)
    may = month_of("R01", "2026-05", 10, 2, amount=200000.0)
    result, _ = run(before + may, min_flagged=2)
    [a] = result.output.anomalies
    assert a.kind == "disputable_amount_up"
    assert a.disputable_amount == 400000.0 and a.baseline_amount == 40000.0
    assert a.amount_ratio == 10.0


def test_retailers_are_judged_against_their_own_history() -> None:
    # R02 is always at 60%; R01 jumps. Only R01 is flagged
    records = history("R01", bad=1) + history("R02", bad=6)
    records += month_of("R01", "2026-05", 10, 6) + month_of("R02", "2026-05", 10, 6)
    result, _ = run(records)
    assert [a.retailer_id for a in result.output.anomalies] == ["R01"]


def test_only_the_last_months_are_checked() -> None:
    # The jump is in February, three months before the data ends: outside a two-month look-back
    records = history(bad=1)[:20]  # Jan, Feb history
    records += month_of("R01", "2026-03", 10, 7)
    records += month_of("R01", "2026-04", 10, 1) + month_of("R01", "2026-05", 10, 1)
    flagged, _ = run(records, look_back_months=3)
    skipped, _ = run(records, look_back_months=2)
    assert [a.month for a in flagged.output.anomalies] == ["2026-03"]
    assert skipped.output.anomalies == []
    assert skipped.output.months_checked == ["2026-04", "2026-05"]


def test_flags_are_sorted_by_amount_and_cite_the_largest_deductions_first() -> None:
    records = history("R01", bad=1) + history("R02", bad=1)
    records += month_of("R01", "2026-05", 10, 6, amount=10000.0)
    records += month_of("R02", "2026-05", 10, 6, amount=30000.0)
    result, _ = run(records, max_evidence=2)
    assert [a.retailer_id for a in result.output.anomalies] == ["R02", "R01"]
    first = result.output.anomalies[0]
    assert len(first.evidence) == 2 and len(first.deduction_ids) == 6
    assert all(e.source == "deductions" for e in first.evidence)
    assert result.output.amount_at_stake_total == 240000.0


def test_confidence_follows_how_much_history_there_is() -> None:
    thin, _ = run(
        history(per_month=6, bad=0) + month_of("R01", "2026-05", 10, 4),
        min_baseline_deductions=10,
    )
    deep, _ = run(history(per_month=20, bad=1) + month_of("R01", "2026-05", 20, 12))
    assert thin.output.anomalies[0].confidence == "low"
    assert deep.output.anomalies[0].confidence == "high"


def test_it_writes_a_kpi_table_only_when_something_is_flagged_and_changes_no_record() -> (
    None
):
    records = history(bad=1) + month_of("R01", "2026-05", 10, 6)
    before = [dict(r) for r in records]
    result, ctx = run(records)
    rows = ctx.store.query(
        "SELECT retailer_id, amount_at_stake FROM kpi.deduction_anomalies"
    )
    assert rows == [{"retailer_id": "R01", "amount_at_stake": 120000.0}]
    assert records == before
    quiet, quiet_ctx = run(history(bad=1))
    assert quiet.output.anomalies == []
    assert "kpi.deduction_anomalies" not in quiet_ctx.store.tables()


def test_a_big_ratio_in_a_small_month_that_could_be_chance_is_not_flagged() -> None:
    # Usual 20%; 3 of 5 is 60%, three times as many, but 3 or more of 5 happens by chance about 6%
    # of the time at a 20% usual rate: not below the 5% bar
    records = history(bad=2) + month_of("R01", "2026-05", 5, 3)
    result, _ = run(records)
    assert result.output.anomalies == []
    # The same ratio over a month four times the size is far beyond chance
    big = history(bad=2) + month_of("R01", "2026-05", 20, 12)
    [a] = run(big)[0].output.anomalies
    assert a.rate_ratio == 3.0 and a.p_value is not None and a.p_value < 0.001
    assert "just luck" in a.why


def test_the_significance_bar_is_a_setting() -> None:
    records = history(bad=2) + month_of("R01", "2026-05", 5, 3)
    strict, _ = run(records)
    lenient, _ = run(records, max_p_value=0.10)
    assert strict.output.anomalies == [] and len(lenient.output.anomalies) == 1
    assert 0.05 < lenient.output.anomalies[0].p_value < 0.10  # type: ignore[operator]


def test_the_binomial_tail_matches_a_hand_worked_value() -> None:
    from .block import binomial_tail

    # P(X >= 3) for 5 trials at 20% = 10(.2^3)(.8^2) + 5(.2^4)(.8) + .2^5 = 0.05792
    assert round(binomial_tail(5, 3, 0.2), 5) == 0.05792
    assert binomial_tail(10, 0, 0.3) == 1.0
    assert binomial_tail(4, 4, 1.0) == 1.0
