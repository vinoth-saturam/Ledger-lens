"""compute_kpis: KPI layer: visits per store per month and sales during each promotion.

Skeleton (stage 1 of the chain in docs/BUILD_PLAN.md): the models and
manifest follow docs/INTERFACES.md; run() returns empty output until the
real logic is written.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from contract.block import Block, BlockContext, BlockResult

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


class ComputeKpisInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    effective_terms: list[AgreementTerms]


class ComputeKpisOutput(BaseModel):
    counts: dict[str, int]


class ComputeKpisSettings(BaseModel):
    """This block has no settings yet."""


class ComputeKpis(Block[ComputeKpisInput, ComputeKpisOutput]):
    name = "compute_kpis"
    input_model = ComputeKpisInput
    output_model = ComputeKpisOutput
    settings_model = ComputeKpisSettings

    def run(
        self, inputs: ComputeKpisInput, ctx: BlockContext
    ) -> BlockResult[ComputeKpisOutput]:
        ComputeKpisSettings.model_validate(ctx.settings)
        ctx.note("skeleton: compute_kpis is not implemented yet")
        return ctx.result(ComputeKpisOutput(counts={}))
