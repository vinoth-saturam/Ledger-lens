"""service/scorecard.py: the validation part of research/scorecard.md as tables."""

from __future__ import annotations

from pathlib import Path

from service import scorecard

SAMPLE = """# Scorecard

- Data: `data/out`
- Generated: 2026-12-12 20:29 UTC
- Run: ok, 25 steps
- Statement 3, seed 42; results statement 3
- Cost $0.0074, 1 model calls, 7.8s

| Record type | Measure | Value |
|---|---|---|
| deductions | coverage | 100.0% |
| deductions | finding accuracy | 100.0% |

## Pass test

| Line | Value | Need | Result |
|---|---|---|---|
| Right agreement_ids | 100.0% (585/585) | >= 90% | PASS |
| Valid deductions filed automatically | 0 | 0 | PASS |

## Cases it must handle

| Tag | Cases | auto-filed |
|---|---|---|
| duplicate | 20 | 18 |

## Cases we got wrong

10 deductions with at least one problem: 10 missed automatic filing

| Deduction | Tags | Problem |
|---|---|---|
| D0060 | - | missed automatic filing: route analyst, exception OVER_LIMIT |

## Run health

| Measure | Count |
|---|---|
| Unclear cases sent to the agent | 0 |

Time and cost per step:

| Step (block) | Seconds |
|---|---|
| load (load_tables) | 0.88 |

## Research: matching methods

| Data | Method |
|---|---|
| clean | A exact keys |
"""


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "scorecard.md"
    path.write_text(text, "utf-8")
    return path


def test_only_the_validation_sections_are_taken(tmp_path: Path) -> None:
    found = scorecard.read(write(tmp_path, SAMPLE))
    assert found is not None
    assert [s["heading"] for s in found["sections"]] == [
        "accuracy", "Pass test", "Cases it must handle", "Cases we got wrong", "Run health",
    ]  # fmt: skip
    assert found["seed"] == 42 and found["data"] == "data/out"
    assert found["generated"] == "2026-12-12 20:29 UTC"
    by = {s["heading"]: s for s in found["sections"]}
    assert by["Pass test"]["header"] == ["Line", "Value", "Need", "Result"]
    assert [r[-1] for r in by["Pass test"]["rows"]] == ["PASS", "PASS"]
    # Run health keeps its counts, not the cost and time table under it
    assert by["Run health"]["header"] == ["Measure", "Count"]
    assert len(by["Run health"]["rows"]) == 1
    assert "10 deductions with at least one problem" in by["Cases we got wrong"]["text"]
    # the research comparisons stay in the file
    assert not any("matching" in s["title"].lower() for s in found["sections"])


def test_no_file_or_a_shorter_file_shows_what_there_is(tmp_path: Path) -> None:
    assert scorecard.read(tmp_path / "missing.md") is None
    assert scorecard.stamp(tmp_path / "missing.md") is None
    short = write(
        tmp_path,
        "# Scorecard\n\n## Pass test\n\n| Line | Result |\n|---|---|\n| a | PASS |\n",
    )
    found = scorecard.read(short)
    assert found is not None and [s["heading"] for s in found["sections"]] == [
        "Pass test"
    ]
    assert found["seed"] is None and found["data"] == ""


def test_nothing_wrong_is_said_rather_than_left_out(tmp_path: Path) -> None:
    text = "# Scorecard\n\n## Cases we got wrong\n\nNone: every deduction matches the key.\n\n## Run health\n\n| Measure | Count |\n|---|---|\n| x | 0 |\n"
    found = scorecard.read(write(tmp_path, text))
    assert found is not None
    wrong = next(s for s in found["sections"] if s["heading"] == "Cases we got wrong")
    assert wrong["rows"] == [] and "None: every deduction" in wrong["text"]


def test_the_committed_scorecard_has_the_pass_test() -> None:
    found = scorecard.read()
    assert found is not None
    pass_test = next(s for s in found["sections"] if s["heading"] == "Pass test")
    assert len(pass_test["rows"]) == 5
