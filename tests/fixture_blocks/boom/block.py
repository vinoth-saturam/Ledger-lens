from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from contract.block import Block, BlockContext, BlockResult


class In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Out(BaseModel):
    summary: str = ""


class Boom(Block[In, Out]):
    name = "boom"
    input_model = In
    output_model = Out

    def run(self, inputs: In, ctx: BlockContext) -> BlockResult[Out]:
        raise RuntimeError("it broke")
