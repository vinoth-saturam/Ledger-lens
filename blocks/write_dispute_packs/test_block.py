from __future__ import annotations

from contract.block import make_context

from .block import WriteDisputePacks, WriteDisputePacksInput


def test_skeleton_runs_and_changes_nothing() -> None:
    result = WriteDisputePacks().run(
        WriteDisputePacksInput(disputes=[]), make_context()
    )
    assert result.output == WriteDisputePacks().output_model(files=[])
    assert result.record.writes == []
