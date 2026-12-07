from __future__ import annotations

from contract.block import make_context

from .block import MatchDeductions, MatchDeductionsInput


def test_skeleton_runs_and_changes_nothing() -> None:
    result = MatchDeductions().run(
        MatchDeductionsInput(effective_terms=[]), make_context()
    )
    assert result.output == MatchDeductions().output_model(
        matches=[], unmatched=0, stats={}
    )
    assert result.record.writes == []
