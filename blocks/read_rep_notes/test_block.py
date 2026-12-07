from __future__ import annotations

from contract.block import make_context

from .block import ReadRepNotes, ReadRepNotesInput


def test_skeleton_runs_and_changes_nothing() -> None:
    result = ReadRepNotes().run(ReadRepNotesInput(), make_context())
    assert result.output == ReadRepNotes().output_model(
        note_flags=[], skipped=0, stats={}
    )
    assert result.record.writes == []
