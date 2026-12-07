"""dispute_judge_agent: Agent for the cases the rules cannot settle.

Skeleton (stage 4 of the chain in docs/BUILD_PLAN.md): the models and
manifest follow docs/INTERFACES.md; run() returns empty output until the
real logic is written.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from contract.block import Block, BlockContext, BlockResult
from contract.graph import GraphFile
from contract.scoring import Evidence

Mechanic = Literal["display", "shelf_placement", "price_cut"]
Finding = Literal[
    "valid", "invalid", "partial", "no_agreement", "insufficient_evidence"
]
Reason = Literal[
    "below_compliance",
    "outside_dates",
    "wrong_stores",
    "duplicate",
    "over_fee",
    "",
    "unclear",
]
DecidedBy = Literal["rules", "agent", "fallback"]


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


class FindingRecord(BaseModel):
    """The finding for one deduction."""

    deduction_id: str
    agreement_ids: list[str]
    finding: Finding
    reason: Reason
    disputable_amount: float = 0.0
    calculation: str = ""
    decided_by: DecidedBy = "rules"
    confidence: float | None = None
    unclear_why: str | None = None
    evidence: list[Evidence] = Field(default_factory=list)


class DisputeJudgeAgentInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    unclear: list[FindingRecord]
    effective_terms: list[AgreementTerms]
    graph: GraphFile


class DisputeJudgeAgentOutput(BaseModel):
    resolved: list[FindingRecord]
    capped: int
    fallbacks: int


class DisputeJudgeAgentSettings(BaseModel):
    max_cases: int = Field(default=50, ge=0)
    max_steps: int = Field(default=12, ge=1, le=50)


class DisputeJudgeAgent(Block[DisputeJudgeAgentInput, DisputeJudgeAgentOutput]):
    name = "dispute_judge_agent"
    input_model = DisputeJudgeAgentInput
    output_model = DisputeJudgeAgentOutput
    settings_model = DisputeJudgeAgentSettings

    def run(
        self, inputs: DisputeJudgeAgentInput, ctx: BlockContext
    ) -> BlockResult[DisputeJudgeAgentOutput]:
        DisputeJudgeAgentSettings.model_validate(ctx.settings)
        ctx.note("skeleton: dispute_judge_agent is not implemented yet")
        return ctx.result(DisputeJudgeAgentOutput(resolved=[], capped=0, fallbacks=0))
