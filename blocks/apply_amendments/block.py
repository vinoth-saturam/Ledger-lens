"""apply_amendments: Apply amendments to agreement terms; the highest-numbered wins per term.

Skeleton (stage 2 of the chain in docs/BUILD_PLAN.md): the models and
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


class Amendment(BaseModel):
    """One amendment file. Only the terms it states are set."""

    agreement_id: str
    number: int
    start_date: date | None = None
    end_date: date | None = None
    stores: list[str] | None = None
    cluster: str | None = None
    monthly_fee: float | None = None
    compliance_threshold_pct: float | None = None
    text: str
    source_file: str


class ApplyAmendmentsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    terms: list[AgreementTerms]
    amendments: list[Amendment]


class ApplyAmendmentsOutput(BaseModel):
    effective_terms: list[AgreementTerms]
    applied: int


class ApplyAmendmentsSettings(BaseModel):
    """This block has no settings yet."""


class ApplyAmendments(Block[ApplyAmendmentsInput, ApplyAmendmentsOutput]):
    name = "apply_amendments"
    input_model = ApplyAmendmentsInput
    output_model = ApplyAmendmentsOutput
    settings_model = ApplyAmendmentsSettings

    def run(
        self, inputs: ApplyAmendmentsInput, ctx: BlockContext
    ) -> BlockResult[ApplyAmendmentsOutput]:
        ApplyAmendmentsSettings.model_validate(ctx.settings)
        ctx.note("skeleton: apply_amendments is not implemented yet")
        return ctx.result(ApplyAmendmentsOutput(effective_terms=[], applied=0))
