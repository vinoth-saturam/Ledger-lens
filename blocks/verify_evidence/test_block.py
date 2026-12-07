from __future__ import annotations

from contract.block import make_context

from .block import VerifyEvidence, VerifyEvidenceInput


def test_skeleton_runs_and_changes_nothing() -> None:
    result = VerifyEvidence().run(
        VerifyEvidenceInput(settled=[], resolved=[], effective_terms=[]), make_context()
    )
    assert result.output == VerifyEvidence().output_model(verified=[], downgraded=0)
    assert result.record.writes == []
