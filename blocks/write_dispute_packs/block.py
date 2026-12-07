"""write_dispute_packs: Evidence packs for auto-filed disputes, to the outbox.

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


class WriteDisputePacksInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    disputes: list[Dispute]


class WriteDisputePacksOutput(BaseModel):
    files: list[str]


class WriteDisputePacksSettings(BaseModel):
    """This block has no settings yet."""


class WriteDisputePacks(Block[WriteDisputePacksInput, WriteDisputePacksOutput]):
    name = "write_dispute_packs"
    input_model = WriteDisputePacksInput
    output_model = WriteDisputePacksOutput
    settings_model = WriteDisputePacksSettings

    def run(
        self, inputs: WriteDisputePacksInput, ctx: BlockContext
    ) -> BlockResult[WriteDisputePacksOutput]:
        WriteDisputePacksSettings.model_validate(ctx.settings)
        ctx.note("skeleton: write_dispute_packs is not implemented yet")
        return ctx.result(WriteDisputePacksOutput(files=[]))
