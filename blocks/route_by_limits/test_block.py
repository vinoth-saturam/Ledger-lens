from __future__ import annotations

from contract.block import make_context

from .block import RouteByLimits, RouteByLimitsInput


def test_skeleton_runs_and_changes_nothing() -> None:
    result = RouteByLimits().run(RouteByLimitsInput(verified=[]), make_context())
    assert result.output == RouteByLimits().output_model(disputes=[])
    assert result.record.writes == []
