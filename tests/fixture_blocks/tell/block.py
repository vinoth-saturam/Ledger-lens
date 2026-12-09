from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from contract.block import Block, BlockContext, BlockResult


class In(BaseModel):
    model_config = ConfigDict(extra="forbid")
    summary: str = ""
    records: list[dict[str, int]] = []
    failed: bool = False
    error: str = ""


class Out(BaseModel):
    summary: str = ""


class Tell(Block[In, Out]):
    """Says what it was given, so a test can read what the flow carried to it."""

    name = "tell"
    input_model = In
    output_model = Out

    def run(self, inputs: In, ctx: BlockContext) -> BlockResult[Out]:
        text = f"{inputs.summary}|{len(inputs.records)}|{inputs.failed}|{inputs.error}"
        return ctx.result(Out(summary=text))
