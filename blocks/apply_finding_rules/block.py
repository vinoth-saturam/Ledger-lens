"""apply_finding_rules: The 7 finding rules in order.

Skeleton (stage 4 of the chain in docs/BUILD_PLAN.md): the models and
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


class Compliance(BaseModel):
    """Compliance of one agreement in one deduction period."""

    agreement_id: str
    period_start: date
    agreement_stores: int
    visited_stores: int
    complying_stores: int
    compliance_rate: float | None = None
    non_complying_visit_ids: list[str] = Field(default_factory=list)
    note_overrides: list[str] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)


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


class ApplyFindingRulesInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    effective_terms: list[AgreementTerms]
    matches: list[Match]
    compliance: list[Compliance]


class ApplyFindingRulesOutput(BaseModel):
    settled: list[FindingRecord]
    unclear: list[FindingRecord]


class ApplyFindingRulesSettings(BaseModel):
    """This block has no settings yet."""


class ApplyFindingRules(Block[ApplyFindingRulesInput, ApplyFindingRulesOutput]):
    name = "apply_finding_rules"
    input_model = ApplyFindingRulesInput
    output_model = ApplyFindingRulesOutput
    settings_model = ApplyFindingRulesSettings

    def run(
        self, inputs: ApplyFindingRulesInput, ctx: BlockContext
    ) -> BlockResult[ApplyFindingRulesOutput]:
        ApplyFindingRulesSettings.model_validate(ctx.settings)
        ctx.note("skeleton: apply_finding_rules is not implemented yet")
        return ctx.result(ApplyFindingRulesOutput(settled=[], unclear=[]))
