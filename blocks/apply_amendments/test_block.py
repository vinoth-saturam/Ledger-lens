from __future__ import annotations

from contract.block import make_context

from .block import ApplyAmendments, ApplyAmendmentsInput


def test_skeleton_runs_and_changes_nothing() -> None:
    result = ApplyAmendments().run(
        ApplyAmendmentsInput(terms=[], amendments=[]), make_context()
    )
    assert result.output == ApplyAmendments().output_model(
        effective_terms=[], applied=0
    )
    assert result.record.writes == []
