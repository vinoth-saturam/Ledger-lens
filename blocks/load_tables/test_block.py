from __future__ import annotations

from contract.block import make_context

from .block import LoadTables, LoadTablesInput


def test_skeleton_runs_and_changes_nothing() -> None:
    result = LoadTables().run(LoadTablesInput(), make_context())
    assert result.output == LoadTables().output_model(tables={})
    assert result.record.writes == []
