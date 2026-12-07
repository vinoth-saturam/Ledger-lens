"""match_deductions: Match each deduction to its agreement or agreements.

Skeleton (stage 3 of the chain in docs/BUILD_PLAN.md): the models and
manifest follow docs/INTERFACES.md; run() returns empty output until the
real logic is written.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from contract.block import Block, BlockContext, BlockResult
from contract.scoring import Evidence

Mechanic = Literal["display", "shelf_placement", "price_cut"]
MatchMethod = Literal["exact", "fuzzy", "model"]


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


class Match(BaseModel):
    """The agreements one deduction names or fits."""

    deduction_id: str
    agreement_ids: list[str]
    method: MatchMethod
    score: float | None = None
    candidates: list[str] = Field(default_factory=list)
    unclear_why: str | None = None
    evidence: list[Evidence] = Field(default_factory=list)


class MatchDeductionsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    effective_terms: list[AgreementTerms]


class MatchDeductionsOutput(BaseModel):
    matches: list[Match]
    unmatched: int
    stats: dict[str, int]


class MatchDeductionsSettings(BaseModel):
    method: Literal["exact", "fuzzy", "model"] = "exact"
    fuzzy_threshold: float = Field(default=0.8, ge=0.0, le=1.0)


class MatchDeductions(Block[MatchDeductionsInput, MatchDeductionsOutput]):
    name = "match_deductions"
    input_model = MatchDeductionsInput
    output_model = MatchDeductionsOutput
    settings_model = MatchDeductionsSettings

    def run(
        self, inputs: MatchDeductionsInput, ctx: BlockContext
    ) -> BlockResult[MatchDeductionsOutput]:
        MatchDeductionsSettings.model_validate(ctx.settings)
        ctx.note("skeleton: match_deductions is not implemented yet")
        return ctx.result(MatchDeductionsOutput(matches=[], unmatched=0, stats={}))
