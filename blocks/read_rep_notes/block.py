"""read_rep_notes: Do the rep's notes say the display or price was not there?

Skeleton (stage 4 of the chain in docs/BUILD_PLAN.md): the models and
manifest follow docs/INTERFACES.md; run() returns empty output until the
real logic is written.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from contract.block import Block, BlockContext, BlockResult

NoteFlagName = Literal["mechanic_absent", "injection_suspected", "ambiguous"]


class NoteFlag(BaseModel):
    """What one visit's rep notes say."""

    visit_id: str
    flag: NoteFlagName
    quote: str | None = None


class ReadRepNotesInput(BaseModel):
    """No inputs: this block reads the store."""


class ReadRepNotesOutput(BaseModel):
    note_flags: list[NoteFlag]
    skipped: int
    stats: dict[str, int]


class ReadRepNotesSettings(BaseModel):
    method: Literal["rules", "model"] = "rules"
    batch_size: int = Field(default=40, ge=1, le=200)


class ReadRepNotes(Block[ReadRepNotesInput, ReadRepNotesOutput]):
    name = "read_rep_notes"
    input_model = ReadRepNotesInput
    output_model = ReadRepNotesOutput
    settings_model = ReadRepNotesSettings

    def run(
        self, inputs: ReadRepNotesInput, ctx: BlockContext
    ) -> BlockResult[ReadRepNotesOutput]:
        ReadRepNotesSettings.model_validate(ctx.settings)
        ctx.note("skeleton: read_rep_notes is not implemented yet")
        return ctx.result(ReadRepNotesOutput(note_flags=[], skipped=0, stats={}))
