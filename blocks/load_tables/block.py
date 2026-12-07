"""load_tables: Raw CSV tables to typed clean tables.

Skeleton (stage 1 of the chain in docs/BUILD_PLAN.md): the models and
manifest follow docs/INTERFACES.md; run() returns empty output until the
real logic is written.
"""

from __future__ import annotations

from pydantic import BaseModel

from contract.block import Block, BlockContext, BlockResult


class LoadTablesInput(BaseModel):
    """No inputs: this block reads the store."""


class LoadTablesOutput(BaseModel):
    tables: dict[str, int]


class LoadTablesSettings(BaseModel):
    """This block has no settings yet."""


class LoadTables(Block[LoadTablesInput, LoadTablesOutput]):
    name = "load_tables"
    input_model = LoadTablesInput
    output_model = LoadTablesOutput
    settings_model = LoadTablesSettings

    def run(
        self, inputs: LoadTablesInput, ctx: BlockContext
    ) -> BlockResult[LoadTablesOutput]:
        LoadTablesSettings.model_validate(ctx.settings)
        ctx.note("skeleton: load_tables is not implemented yet")
        return ctx.result(LoadTablesOutput(tables={}))
