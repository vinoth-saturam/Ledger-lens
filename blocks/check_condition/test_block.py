from __future__ import annotations

from typing import Any

import pytest

from contract.block import make_context

from .block import CheckCondition, CheckConditionInput

ROWS = [{"amount": 10}, {"amount": 5.5}, {"other": 1}, {"amount": "x"}]


def check(settings: dict[str, Any], **inp: Any) -> Any:
    ctx = make_context(settings=settings)
    return CheckCondition().run(CheckConditionInput(**inp), ctx).output


@pytest.mark.parametrize(
    ("settings", "inp", "passed", "measured"),
    [
        (
            {"measure": "count", "operator": ">", "threshold": 3},
            {"records": ROWS},
            True,
            4,
        ),
        ({"measure": "count", "operator": ">", "threshold": 0}, {}, False, 0),
        (
            {"measure": "sum", "field": "amount", "operator": ">=", "threshold": 15.5},
            {"records": ROWS},
            True,
            15.5,
        ),
        (
            {"measure": "sum", "field": "amount", "operator": "<", "threshold": 15},
            {"records": ROWS},
            False,
            15.5,
        ),
        (
            {"measure": "max", "field": "amount", "operator": "==", "threshold": 10},
            {"records": ROWS},
            True,
            10,
        ),
        (
            {"measure": "value", "operator": "!=", "threshold": 3},
            {"value": 3},
            False,
            3,
        ),
        ({"measure": "value", "operator": "<=", "threshold": 3}, {}, True, 0),
    ],
)
def test_answers_the_question(
    settings: dict[str, Any], inp: dict[str, Any], passed: bool, measured: float
) -> None:
    out = check(settings, **inp)
    assert out.passed is passed and out.measured == measured
    assert ("true" if passed else "false") in out.summary


def test_sum_needs_a_field() -> None:
    with pytest.raises(ValueError, match="needs the field"):
        check({"measure": "sum"}, records=ROWS)


def test_it_reads_and_writes_nothing() -> None:
    ctx = make_context(settings={"measure": "count"})
    result = CheckCondition().run(CheckConditionInput(records=ROWS), ctx)
    assert result.record.reads == [] and result.record.writes == []
    assert result.record.decisions[0].decision == "true"
