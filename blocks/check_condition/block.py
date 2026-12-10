"""check_condition: answer a yes or no question about a number or a list of records.

A general block, the "If" of a flow. It measures something (a value it is given, how many
records there are, or the sum or largest of one field of them), compares it with a
threshold, and hands on `passed`. A step connected "If true" runs when the answer is yes;
a step connected "If false" runs when it is no. It reads nothing and writes nothing.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from contract.block import Block, BlockContext, BlockResult

Measure = Literal["value", "count", "sum", "max"]
Operator = Literal[">", ">=", "<", "<=", "==", "!="]
COMPARE = {
    ">": lambda a, b: a > b,
    ">=": lambda a, b: a >= b,
    "<": lambda a, b: a < b,
    "<=": lambda a, b: a <= b,
    "==": lambda a, b: a == b,
    "!=": lambda a, b: a != b,
}


class CheckConditionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: float | None = None
    records: list[dict[str, Any]] = Field(default_factory=list)


class CheckConditionOutput(BaseModel):
    passed: bool = False
    measured: float = 0.0
    summary: str = ""


class CheckConditionSettings(BaseModel):
    measure: Measure = "count"
    field: str = ""
    operator: Operator = ">"
    threshold: float = 0.0


def _numbers(records: list[dict[str, Any]], field: str) -> list[float]:
    found = []
    for r in records:
        try:
            found.append(float(r[field]))
        except (KeyError, TypeError, ValueError):
            continue
    return found


class CheckCondition(Block[CheckConditionInput, CheckConditionOutput]):
    name = "check_condition"
    input_model = CheckConditionInput
    output_model = CheckConditionOutput
    settings_model = CheckConditionSettings

    def run(
        self, inputs: CheckConditionInput, ctx: BlockContext
    ) -> BlockResult[CheckConditionOutput]:
        s = CheckConditionSettings.model_validate(ctx.settings)
        if s.measure == "value":
            measured = inputs.value if inputs.value is not None else 0.0
            what = "the value"
        elif s.measure == "count":
            measured = float(len(inputs.records))
            what = "the number of records"
        else:
            if not s.field:
                raise ValueError(f"measure {s.measure!r} needs the field setting")
            numbers = _numbers(inputs.records, s.field)
            if s.measure == "sum":
                measured, what = sum(numbers), f"the sum of {s.field}"
            else:
                measured, what = max(numbers, default=0.0), f"the largest {s.field}"
        passed = COMPARE[s.operator](measured, s.threshold)
        summary = (
            f"{what} is {measured:g}; {s.operator} {s.threshold:g} is "
            f"{'true' if passed else 'false'}"
        )
        ctx.decide("condition", "true" if passed else "false", summary)
        ctx.note(summary)
        return ctx.result(
            CheckConditionOutput(passed=passed, measured=measured, summary=summary)
        )
