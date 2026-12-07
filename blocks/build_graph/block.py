"""build_graph: Retailer, store, cluster, product and agreement graph.

Skeleton (stage 2 of the chain in docs/BUILD_PLAN.md): the models and
manifest follow docs/INTERFACES.md; run() returns empty output until the
real logic is written.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from contract.block import Block, BlockContext, BlockResult
from contract.graph import GraphFile

Mechanic = Literal["display", "shelf_placement", "price_cut"]


class AgreementTerms(BaseModel):
    """The terms of one agreement. After apply_amendments these are the effective terms."""

    agreement_id: str
    retailer_id: str
    promo_code: str | None = None
    mechanic: Mechanic
    products: list[str] = Field(default_factory=list)
    stores: list[str] = Field(default_factory=list)
    cluster: str | None = None
    start_date: date
    end_date: date
    monthly_fee: float
    compliance_threshold_pct: float
    shelf_share_pct: float | None = None
    amended_by: list[str] = Field(default_factory=list)
    text: str
    source_files: list[str] = Field(default_factory=list)


class BuildGraphInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    effective_terms: list[AgreementTerms]


class BuildGraphOutput(BaseModel):
    graph: GraphFile


class BuildGraphSettings(BaseModel):
    """This block has no settings yet."""


class BuildGraph(Block[BuildGraphInput, BuildGraphOutput]):
    name = "build_graph"
    input_model = BuildGraphInput
    output_model = BuildGraphOutput
    settings_model = BuildGraphSettings

    def run(
        self, inputs: BuildGraphInput, ctx: BlockContext
    ) -> BlockResult[BuildGraphOutput]:
        BuildGraphSettings.model_validate(ctx.settings)
        ctx.note("skeleton: build_graph is not implemented yet")
        return ctx.result(BuildGraphOutput(graph=GraphFile(nodes=[])))
