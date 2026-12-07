from __future__ import annotations

from contract.block import make_context

from .block import ComputeKpis, ComputeKpisInput


def test_skeleton_runs_and_changes_nothing() -> None:
    result = ComputeKpis().run(ComputeKpisInput(effective_terms=[]), make_context())
    assert result.output == ComputeKpis().output_model(counts={})
    assert result.record.writes == []
