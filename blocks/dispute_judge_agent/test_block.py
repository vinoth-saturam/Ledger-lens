from __future__ import annotations

from contract.block import make_context
from contract.graph import GraphFile

from .block import DisputeJudgeAgent, DisputeJudgeAgentInput


def test_skeleton_runs_and_changes_nothing() -> None:
    result = DisputeJudgeAgent().run(
        DisputeJudgeAgentInput(
            unclear=[], effective_terms=[], graph=GraphFile(nodes=[])
        ),
        make_context(),
    )
    assert result.output == DisputeJudgeAgent().output_model(
        resolved=[], capped=0, fallbacks=0
    )
    assert result.record.writes == []
