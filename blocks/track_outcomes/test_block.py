from __future__ import annotations

from contract.block import make_context

from .block import TrackOutcomes, TrackOutcomesInput


def test_skeleton_runs_and_changes_nothing() -> None:
    result = TrackOutcomes().run(TrackOutcomesInput(disputes=[]), make_context())
    assert result.output == TrackOutcomes().output_model(
        ledger=[], summary="", by_retailer=[], by_reason=[]
    )
    assert result.record.writes == []
