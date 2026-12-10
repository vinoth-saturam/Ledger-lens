from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from contract.block import Block, BlockContext, BlockResult


class In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Out(BaseModel):
    summary: str = ""
    records: list[dict[str, int]] = []


class OkStep(Block[In, Out]):
    name = "ok_step"
    input_model = In
    output_model = Out

    def run(self, inputs: In, ctx: BlockContext) -> BlockResult[Out]:
        return ctx.result(Out(summary="ok step ran", records=[{"n": 1}]))
