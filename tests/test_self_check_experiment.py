"""T5: with the self-check, no injected fault reaches an automatic filing."""

from __future__ import annotations

from pathlib import Path

from research.experiments import real_model, self_check
from tests.test_thin_chain import data_dir  # noqa: F401  (fixture)


def test_the_check_stops_every_injected_fault_and_holds_no_correct_filing(
    data_dir: Path,  # noqa: F811
) -> None:
    m = self_check.measure(real_model.build_world(data_dir))
    without = sum(a.filed_wrongly for a in m["arms"]["without"])
    with_check = sum(a.filed_wrongly for a in m["arms"]["with"])
    assert without > 0
    assert with_check == 0
    assert m["false_holds"] == []
    assert all(a.valid_filed == 0 for a in m["arms"]["with"])
