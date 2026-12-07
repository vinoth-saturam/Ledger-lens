from __future__ import annotations

from contract.block import make_context

from .block import ApplyFindingRules, ApplyFindingRulesInput


def test_skeleton_runs_and_changes_nothing() -> None:
    result = ApplyFindingRules().run(
        ApplyFindingRulesInput(effective_terms=[], matches=[], compliance=[]),
        make_context(),
    )
    assert result.output == ApplyFindingRules().output_model(settled=[], unclear=[])
    assert result.record.writes == []
