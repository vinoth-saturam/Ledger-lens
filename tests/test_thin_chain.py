"""The thin agreement and matching chain, wired through the real runner on seed-42 data."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest
import yaml

from usecase.run import run_usecase

ROOT = Path(__file__).resolve().parents[1]
STEPS = [
    {"id": "load", "block": "load_tables"},
    {"id": "parse", "block": "parse_agreement_terms"},
    {
        "id": "extract",
        "block": "extract_agreement_terms",
        "inputs": {"terms": "$parse.terms", "unparsed": "$parse.unparsed"},
    },
    {
        "id": "agreements",
        "block": "consolidate_amendments",
        "inputs": {"terms": "$extract.terms"},
    },
    {
        "id": "match",
        "block": "match_deductions",
        "inputs": {
            "agreements": "$agreements.agreements",
            "unreadable": "$agreements.unreadable",
        },
    },
    {
        "id": "refs",
        "block": "read_deduction_references",
        "inputs": {"matches": "$match.matches", "agreements": "$agreements.agreements"},
    },
]


@pytest.fixture(scope="module")
def data_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    spec = importlib.util.spec_from_file_location(
        "gen_main", ROOT / "data" / "generate.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(ROOT / "data"))
    spec.loader.exec_module(module)
    out = tmp_path_factory.mktemp("thin_chain")
    module.generate(42, out)
    return out


def test_matches_for_all_600_deductions_equal_the_answer_key(
    data_dir: Path, tmp_path: Path
) -> None:
    usecase = {
        "name": "thin-chain",
        "outbox": str(tmp_path / "outbox"),
        "steps": STEPS,
    }
    path = tmp_path / "usecase.yaml"
    path.write_text(yaml.safe_dump(usecase), encoding="utf-8")
    result = run_usecase(
        path,
        data_dir=data_dir,
        model=None,
        unattended=True,
        write_record=False,
        log=lambda _line: None,
    )
    assert result.record.status == "ok", result.record.error
    matches = result.outputs["refs"].model_dump()["matches"]
    assert len(matches) == 600
    key = json.loads(
        (data_dir / "_key" / "answer_key.json").read_text(encoding="utf-8")
    )
    expected = {
        r["deduction_id"]: r["agreement_ids"] for r in key["records"]["deductions"]
    }
    wrong = [
        m["deduction_id"]
        for m in matches
        if sorted(m["agreement_ids"]) != expected[m["deduction_id"]]
    ]
    assert wrong == []
    assert not any(m["unclear"] for m in matches)
