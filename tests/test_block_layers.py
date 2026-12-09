"""blocks/layers.yaml puts every block in exactly one layer."""

from __future__ import annotations

import yaml

from contract.manifest import find_block_dirs
from usecase.run import ROOT


def test_every_block_is_in_exactly_one_layer() -> None:
    layers = yaml.safe_load((ROOT / "blocks" / "layers.yaml").read_text("utf-8"))
    listed = list(layers["core"])
    for group in ("area", "subject"):
        for names in layers[group].values():
            listed += names
    folders = {d.name for d in find_block_dirs(ROOT) if d.parent == ROOT / "blocks"}
    assert sorted(listed) == sorted(set(listed)), "a block is in two layers"
    assert set(listed) == folders, (
        f"not in layers.yaml: {sorted(folders - set(listed))}; "
        f"no such block: {sorted(set(listed) - folders)}"
    )
