from __future__ import annotations

from contract.block import make_context

from .block import ReadAgreements, ReadAgreementsInput


def test_skeleton_runs_and_changes_nothing() -> None:
    result = ReadAgreements().run(ReadAgreementsInput(), make_context())
    assert result.output == ReadAgreements().output_model(
        terms=[], amendments=[], repairs=0, failed=[]
    )
    assert result.record.writes == []
