"""route_by_limits: Auto-file within the limit; everything else to the analyst.

Skeleton (stage 5 of the chain in docs/BUILD_PLAN.md): the models and
manifest follow docs/INTERFACES.md; run() returns empty output until the
real logic is written.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from contract.block import Block, BlockContext, BlockResult
from contract.scoring import Evidence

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
Route = Literal["auto_filed", "analyst", "none"]
DecidedBy = Literal["rules", "agent", "fallback"]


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


class Dispute(BaseModel):
    """One deduction with its route: a `deductions` record in results.json."""

    deduction_id: str
    agreement_ids: list[str]
    finding: Finding
    reason: Reason
    disputable_amount: float
    route: Route
    evidence: list[Evidence]
    why_route: str = ""
    calculation: str = ""
    decided_by: DecidedBy = "rules"
    detail: dict[str, Any] = Field(default_factory=dict)


class RouteByLimitsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    verified: list[FindingRecord]


class RouteByLimitsOutput(BaseModel):
    disputes: list[Dispute]


class RouteByLimitsSettings(BaseModel):
    auto_file_limit_inr: int | None = Field(default=None, ge=0)


class RouteByLimits(Block[RouteByLimitsInput, RouteByLimitsOutput]):
    name = "route_by_limits"
    input_model = RouteByLimitsInput
    output_model = RouteByLimitsOutput
    settings_model = RouteByLimitsSettings

    def run(
        self, inputs: RouteByLimitsInput, ctx: BlockContext
    ) -> BlockResult[RouteByLimitsOutput]:
        RouteByLimitsSettings.model_validate(ctx.settings)
        ctx.note("skeleton: route_by_limits is not implemented yet")
        return ctx.result(RouteByLimitsOutput(disputes=[]))
