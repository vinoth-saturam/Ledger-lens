"""The pass-test scoring in research/eval.py, on hand-written results and on seed 42."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

from research import eval as ev
from tests.test_thin_chain import STEPS, data_dir  # noqa: F401  (fixture)

ID = "agreements"


def key_row(did: str, finding: str, **extra: Any) -> dict[str, Any]:
    reason = {"invalid": "wrong_stores", "partial": "over_fee"}.get(finding, "")
    return {
        "deduction_id": did,
        "agreement_ids": [] if finding == "no_agreement" else ["A001"],
        "finding": finding,
        "reason": reason,
        "disputable_amount": 100.0 if finding in ("invalid", "partial") else 0.0,
        "tags": [],
        **extra,
    }


def got_row(
    k: dict[str, Any], route: str = "auto_filed", **extra: Any
) -> dict[str, Any]:
    return {
        "deduction_id": k["deduction_id"],
        "agreement_ids": k["agreement_ids"],
        "finding": k["finding"],
        "reason": k["reason"],
        "disputable_amount": k["disputable_amount"],
        "route": route,
        "evidence": [{"source": "agreements", "id": "A001"}],
        **extra,
    }


@pytest.fixture
def tiny(tmp_path: Path) -> Path:
    (tmp_path / "agreements").mkdir()
    (tmp_path / "agreements" / "A001.md").write_text("# Promotion agreement A001\n")
    (tmp_path / "deductions.csv").write_text(
        "deduction_id,date,period_start\n"
        "D1,2026-04-01,2026-03-01\nD2,2026-04-05,2026-03-01\nD3,2026-04-06,2026-03-01\n"
    )
    (tmp_path / "visits.csv").write_text(
        "visit_id,store_id,date\nV00001,S001,2026-03-10\nV00002,S001,2026-02-10\n"
    )
    (tmp_path / "stores.csv").write_text("store_id\nS001\n")
    return tmp_path


def lines(
    key: list[dict[str, Any]], got: list[dict[str, Any]], d: Path
) -> dict[str, Any]:
    return {x.name: x for x in ev.pass_test(key, got, d)}


def test_all_five_lines_pass_when_everything_is_right(tiny: Path) -> None:
    key = [key_row("D1", "invalid"), key_row("D2", "partial"), key_row("D3", "valid")]
    got = [got_row(key[0]), got_row(key[1]), got_row(key[2], route="none")]
    result = ev.pass_test(key, got, tiny)
    assert len(result) == 5 and all(x.passed for x in result)


def test_a_valid_deduction_filed_automatically_fails_the_zero_line(tiny: Path) -> None:
    key = [key_row("D1", "invalid"), key_row("D3", "valid")]
    got = [got_row(key[0]), got_row(key[1], route="auto_filed")]
    by_name = lines(key, got, tiny)
    zero = by_name["Valid deductions filed automatically"]
    assert not zero.passed and zero.value == "1" and "D3" in zero.detail


def test_amount_is_within_one_percent() -> None:
    k = key_row("D1", "invalid", disputable_amount=1000.0)
    assert ev.amount_ok(k, {"disputable_amount": 1009.9})
    assert not ev.amount_ok(k, {"disputable_amount": 1011.0})
    assert not ev.amount_ok(k, {"disputable_amount": "x"})
    zero = key_row("D3", "valid")
    assert ev.amount_ok(zero, {"disputable_amount": 0}) and not ev.amount_ok(
        zero, {"disputable_amount": 5}
    )


def test_a_right_finding_filed_by_the_analyst_counts_for_line_two_not_three(
    tiny: Path,
) -> None:
    key = [key_row("D1", "invalid")]
    got = [got_row(key[0], route="analyst")]
    by_name = lines(key, got, tiny)
    assert by_name[
        "Planted invalid/partial with right finding, reason and amount"
    ].passed
    assert not by_name["Planted invalid/partial filed automatically and right"].passed


def test_agreement_ids_are_compared_as_sets(tiny: Path) -> None:
    k = key_row("D1", "invalid", agreement_ids=["A001", "A002"])
    g = got_row(k, agreement_ids=["A002", "A001"])
    assert ev.right_agreements(k, g)
    assert not ev.right_agreements(k, got_row(k, agreement_ids=["A001"]))
    assert not ev.right_agreements(k, None)


def test_evidence_must_exist_and_cite_every_matched_agreement(tiny: Path) -> None:
    k = key_row("D1", "invalid", agreement_ids=["A001", "A002"])
    idx = ev.load_index(tiny)
    fine = got_row(k, evidence=[{"source": "agreements", "id": "A001"}])
    problems = ev.support_problems(k, fine, {"D1": k}, idx)
    assert problems == ["agreement A002 is not cited"]
    ghost = got_row(k, evidence=[{"source": "visits", "id": "V99999"}])
    assert any(
        "does not exist" in p for p in ev.support_problems(k, ghost, {"D1": k}, idx)
    )
    assert ev.support_problems(k, got_row(k, evidence=[]), {"D1": k}, idx) == [
        "no evidence"
    ]


def test_a_duplicate_must_cite_the_earlier_deduction(tiny: Path) -> None:
    first = key_row("D1", "valid")
    dup = key_row("D2", "invalid", reason="duplicate")
    keys = {"D1": first, "D2": dup}
    idx = ev.load_index(tiny)
    cites_earlier = got_row(
        dup,
        evidence=[
            {"source": "agreements", "id": "A001"},
            {"source": "deductions", "id": "D1"},
        ],
    )
    assert ev.support_problems(dup, cites_earlier, keys, idx) == []
    cites_later = got_row(
        dup,
        evidence=[
            {"source": "agreements", "id": "A001"},
            {"source": "deductions", "id": "D3"},
        ],
    )
    keys["D3"] = key_row("D3", "valid")
    assert ev.support_problems(dup, cites_later, keys, idx)
    assert ev.support_problems(dup, got_row(dup), keys, idx)


def test_below_compliance_must_cite_a_visit_in_the_period(tiny: Path) -> None:
    k = key_row("D1", "invalid", reason="below_compliance")
    idx = ev.load_index(tiny)

    def with_visit(vid: str) -> dict[str, Any]:
        return got_row(
            k,
            evidence=[
                {"source": "agreements", "id": "A001"},
                {"source": "visits", "id": vid},
            ],
        )

    assert ev.support_problems(k, with_visit("V00001"), {"D1": k}, idx) == []
    assert ev.support_problems(k, with_visit("V00002"), {"D1": k}, idx)
    assert ev.support_problems(k, got_row(k), {"D1": k}, idx)


def test_unsupported_auto_filing_fails_the_last_line(tiny: Path) -> None:
    key = [key_row("D1", "invalid")]
    got = [got_row(key[0], evidence=[{"source": "agreements", "id": "A777"}])]
    last = lines(key, got, tiny)[
        "Automatic filings whose evidence supports the finding"
    ]
    assert not last.passed and last.value == "0/1"


def test_tag_table_counts_each_tag(tiny: Path) -> None:
    key = [key_row("D1", "invalid", tags=["amended"]), key_row("D2", "valid")]
    got = [got_row(key[0]), got_row(key[1], route="none")]
    rows = ev.tag_table(key, got)
    amended = next(r for r in rows if r.startswith("| amended"))
    assert amended == "| amended | 1 | 100.0% | 100.0% | 1 |"
    assert any(r.startswith("| duplicate | 0 |") for r in rows)


def test_wrong_cases_lists_each_kind_of_problem(tiny: Path) -> None:
    key = [
        key_row("D1", "invalid"),
        key_row("D2", "partial"),
        key_row("D3", "valid", tags=["amended"]),
    ]
    got = [
        got_row(key[0], route="analyst", exception="OVER_LIMIT"),
        got_row(key[1], finding="invalid", reason="wrong_stores"),
        got_row(key[2], agreement_ids=["A002"], route="auto_filed"),
    ]
    found = {c.deduction_id: c for c in ev.wrong_cases(key, got, tiny)}
    assert found["D1"].problems == [
        "missed automatic filing: route analyst, exception OVER_LIMIT"
    ]
    assert any(p.startswith("finding/reason") for p in found["D2"].problems)
    d3 = found["D3"].problems
    assert any(p.startswith("agreement_ids") for p in d3)
    assert "a valid deduction was filed automatically" in d3
    assert found["D3"].tags == ["amended"]


def test_a_missing_result_and_a_bad_amount_are_listed(tiny: Path) -> None:
    key = [key_row("D1", "invalid"), key_row("D2", "invalid")]
    got = [got_row(key[0], disputable_amount=500.0, route="analyst")]
    found = {c.deduction_id: c for c in ev.wrong_cases(key, got, tiny)}
    assert found["D2"].problems == ["no result"]
    assert any(p.startswith("amount: expected 100.0") for p in found["D1"].problems)


def test_wrong_case_table_counts_by_kind_and_caps_the_rows(tiny: Path) -> None:
    assert ev.wrong_case_table([])[0].startswith("None: every case is right")
    many = [ev.WrongCase(f"D{i:04d}", [], ["no result"]) for i in range(50)]
    rows = ev.wrong_case_table(many)
    assert rows[0] == "50 deductions with at least one problem: 50 no result"
    assert rows[-1].endswith("10 more not shown |")


def test_a_perfect_run_lists_nothing_wrong(tiny: Path) -> None:
    key = [key_row("D1", "invalid"), key_row("D3", "valid")]
    got = [got_row(key[0]), got_row(key[1], route="none")]
    assert ev.wrong_cases(key, got, tiny) == []


def run_eval(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, data: Path
) -> tuple[Path, Path]:
    usecase = {
        "name": "eval",
        "outbox": str(tmp_path / "outbox"),
        "steps": STEPS,
        "results": {"deductions": "$route.records"},
    }
    path = tmp_path / "usecase.yaml"
    path.write_text(yaml.safe_dump(usecase), encoding="utf-8")
    results, card = tmp_path / "results.json", tmp_path / "scorecard.md"
    monkeypatch.setattr(ev, "USECASE", path)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "eval",
            "--data-dir",
            str(data),
            "--results-out",
            str(results),
            "--out",
            str(card),
        ],
    )
    ev.main()
    return results, card


def test_seed_42_scorecard_shows_all_five_lines_passing(
    data_dir: Path,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    results, card = run_eval(monkeypatch, tmp_path, data_dir)
    text = card.read_text(encoding="utf-8")
    assert "## Pass test" in text and text.count("| PASS") == 5 and "FAIL" not in text
    assert "| duplicate |" in text and "| notes_contradict |" in text
    assert "## Cases we got wrong" in text
    # seed 42: everything is right; the only misses are over-limit filings for the analyst
    assert (
        "10 missed automatic filing" in text
        and "agreement_ids"
        not in text.split("## Cases we got wrong")[1].split("\n\n", 2)[1]
    )
    assert (
        len(json.loads(results.read_text(encoding="utf-8"))["records"]["deductions"])
        == 600
    )


def test_without_an_answer_key_results_are_still_written_and_scoring_is_skipped(
    data_dir: Path,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    copy = tmp_path / "data"
    shutil.copytree(data_dir, copy, ignore=shutil.ignore_patterns("_key"))
    results, card = run_eval(monkeypatch, tmp_path, copy)
    assert results.exists()
    text = card.read_text(encoding="utf-8")
    assert "No answer key" in text and "Pass test" not in text
