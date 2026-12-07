"""track_outcomes: Ledger of disputes filed, amounts and status.

Skeleton (stage 6 of the chain in docs/BUILD_PLAN.md): the models and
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


class TrackOutcomesInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    disputes: list[Dispute]


class TrackOutcomesOutput(BaseModel):
    ledger: list[dict[str, Any]]
    summary: str
    by_retailer: list[dict[str, Any]]
    by_reason: list[dict[str, Any]]


class TrackOutcomesSettings(BaseModel):
    """This block has no settings yet."""


class TrackOutcomes(Block[TrackOutcomesInput, TrackOutcomesOutput]):
    name = "track_outcomes"
    input_model = TrackOutcomesInput
    output_model = TrackOutcomesOutput
    settings_model = TrackOutcomesSettings

    def run(
        self, inputs: TrackOutcomesInput, ctx: BlockContext
    ) -> BlockResult[TrackOutcomesOutput]:
        TrackOutcomesSettings.model_validate(ctx.settings)
        ctx.note("skeleton: track_outcomes is not implemented yet")
        return ctx.result(
            TrackOutcomesOutput(ledger=[], summary="", by_retailer=[], by_reason=[])
        )
