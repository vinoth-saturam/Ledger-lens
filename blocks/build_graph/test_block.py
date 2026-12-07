from __future__ import annotations

from contract.block import make_context
from contract.graph import GraphFile

from .block import BuildGraph, BuildGraphInput


def test_skeleton_runs_and_changes_nothing() -> None:
    result = BuildGraph().run(BuildGraphInput(effective_terms=[]), make_context())
    assert result.output == BuildGraph().output_model(graph=GraphFile(nodes=[]))
    assert result.record.writes == []
