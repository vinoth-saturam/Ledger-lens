"""The two commands of the gate, offline, on a generated seed: `make demo` and `make eval`.

They run as the Makefile runs them (`python -m usecase.run ... --dry-run` and
`python -m research.eval`), with no model configured. Then the results are held to the
rules that must never break: no valid deduction is filed automatically, only
invalid or partial ones within the limit are, and every cited id exists.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from research.eval import load_index
from tests.test_thin_chain import data_dir  # noqa: F401  (fixture)
from usecase.run import ROOT

OFFLINE = {**os.environ, "MODEL_PROVIDER": ""}


def run_module(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", *args],
        cwd=ROOT,
        env=OFFLINE,
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )


@pytest.fixture(scope="module")
def eval_run(
    data_dir: Path,  # noqa: F811
    tmp_path_factory: pytest.TempPathFactory,
) -> tuple[subprocess.CompletedProcess[str], Path, Path]:
    out = tmp_path_factory.mktemp("eval")
    results, card = out / "results.json", out / "scorecard.md"
    done = run_module(
        "research.eval",
        "--data-dir",
        str(data_dir),
        "--results-out",
        str(results),
        "--out",
        str(card),
    )
    return done, results, card


def records(results: Path) -> list[dict[str, Any]]:
    loaded = json.loads(results.read_text(encoding="utf-8"))
    assert loaded["complete"] is True and loaded["errors"] == []
    return list(loaded["records"]["deductions"])


def test_demo_runs_every_step_offline(data_dir: Path) -> None:  # noqa: F811
    done = run_module(
        "usecase.run", "usecase/usecase.yaml", "--dry-run", "--data-dir", str(data_dir)
    )
    assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-2000:]
    assert "Run ok: 18/18 steps, 0 model calls" in done.stdout
    assert "Model: none configured" in done.stdout


def test_eval_runs_offline_and_writes_results_and_the_scorecard(
    eval_run: tuple[subprocess.CompletedProcess[str], Path, Path],
) -> None:
    done, results, card = eval_run
    assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-2000:]
    assert len(records(results)) == 600
    text = card.read_text(encoding="utf-8")
    assert text.count("| PASS") == 5 and "FAIL" not in text


def test_no_valid_deduction_is_filed_automatically(
    eval_run: tuple[subprocess.CompletedProcess[str], Path, Path],
) -> None:
    _, results, _ = eval_run
    rows = records(results)
    valid = [r for r in rows if r["finding"] == "valid"]
    assert valid and all(r["route"] != "auto_filed" for r in valid)
    auto = [r for r in rows if r["route"] == "auto_filed"]
    assert auto and all(r["finding"] in ("invalid", "partial") for r in auto)


def test_automatic_filings_are_within_the_limit_with_no_exception(
    data_dir: Path,  # noqa: F811
    eval_run: tuple[subprocess.CompletedProcess[str], Path, Path],
) -> None:
    _, results, _ = eval_run
    limit = json.loads((data_dir / "meta.json").read_text(encoding="utf-8"))["params"][
        "auto_file_limit_inr"
    ]
    for r in records(results):
        if r["route"] == "auto_filed":
            assert r["disputable_amount"] <= limit
            assert not r.get("exception")


def test_every_cited_id_exists_in_the_data(
    data_dir: Path,  # noqa: F811
    eval_run: tuple[subprocess.CompletedProcess[str], Path, Path],
) -> None:
    _, results, _ = eval_run
    index = load_index(data_dir)
    missing = [
        (r["deduction_id"], e["source"], e["id"])
        for r in records(results)
        for e in r["evidence"]
        if e["id"] not in index.ids.get(e["source"], set())
    ]
    assert missing == []


def test_every_record_has_a_route_and_evidence(
    eval_run: tuple[subprocess.CompletedProcess[str], Path, Path],
) -> None:
    _, results, _ = eval_run
    for r in records(results):
        assert r["route"] in ("auto_filed", "analyst", "none")
        assert r["evidence"]
