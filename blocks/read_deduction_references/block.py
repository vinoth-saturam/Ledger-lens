"""read_deduction_references: thin version. No model yet.

The real block asks the model which agreement an unclear reference means, limited to
the candidate list. This one returns every match unchanged, so unclear ones stay
unclear and later steps hand them to the agent or the analyst.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from contract.block import Block, BlockContext, BlockResult

EvidenceSource = Literal["deductions", "visits", "stores", "agreements"]
MatchMethod = Literal[
    "named_id", "named_code", "fuzzy", "fit", "model", "agent", "none"
]


class Evidence(BaseModel):
    source: EvidenceSource
    id: str
    quote: str | None = None


class Match(BaseModel):
    deduction_id: str
    retailer_id: str
    agreement_ids: list[str]
    method: MatchMethod
    score: float = 1.0
    named: list[str] = Field(default_factory=list)
    unclear: bool = False
    candidates: list[str] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)


class AgreementRef(BaseModel):
    """The one field of EffectiveTerms this block needs; other fields are ignored."""

    agreement_id: str


class ReadDeductionReferencesInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    matches: list[Match]
    agreements: list[AgreementRef] = Field(default_factory=list)


class ReadDeductionReferencesOutput(BaseModel):
    matches: list[Match]
    still_unclear: int
    summary: str = ""


class ReadDeductionReferencesSettings(BaseModel):
    use_model: bool = False


class ReadDeductionReferences(
    Block[ReadDeductionReferencesInput, ReadDeductionReferencesOutput]
):
    name = "read_deduction_references"
    input_model = ReadDeductionReferencesInput
    output_model = ReadDeductionReferencesOutput
    settings_model = ReadDeductionReferencesSettings

    def run(
        self, inputs: ReadDeductionReferencesInput, ctx: BlockContext
    ) -> BlockResult[ReadDeductionReferencesOutput]:
        unclear = sum(1 for m in inputs.matches if m.unclear)
        summary = f"{len(inputs.matches)} matches passed on, {unclear} still unclear"
        ctx.note(summary)
        return ctx.result(
            ReadDeductionReferencesOutput(
                matches=inputs.matches, still_unclear=unclear, summary=summary
            )
        )
