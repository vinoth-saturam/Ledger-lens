from __future__ import annotations

from contract.block import make_context

from .block import ComputeCompliance, ComputeComplianceInput


def test_skeleton_runs_and_changes_nothing() -> None:
    result = ComputeCompliance().run(
        ComputeComplianceInput(effective_terms=[], matches=[], note_flags=[]),
        make_context(),
    )
    assert result.output == ComputeCompliance().output_model(compliance=[])
    assert result.record.writes == []
