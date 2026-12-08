"""The real-model harness, run with scripted models so it is tested before any spend."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

import pytest

from contract.model import FakeModel, Message
from research.experiments import real_model as rm
from tests.test_thin_chain import data_dir  # noqa: F401  (fixture)

FORM_NAME = {"retailer_id": "retailer"}


@pytest.fixture(scope="module")
def world(data_dir: Path) -> rm.World:  # noqa: F811
    return rm.build_world(data_dir)


def squash(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def reply(tool: str, **args: Any) -> str:
    return json.dumps({"thought": "scripted", "tool": tool, "args": args})


def extract_fake(world: rm.World) -> Any:
    truth = {t["file_id"]: t for t in world.terms}

    def answer(sent: list[Message]) -> str:
        user = sent[1].content
        file_id = re.match(r"File (\S+) is", user).group(1)  # type: ignore[union-attr]
        t = truth[file_id]
        form: dict[str, Any] = {
            "retailer": t["retailer_id"],
            "store_ids": t["stores"],
            "cluster": t["cluster"],
            "product_ids": t["products"],
            "mechanic": t["mechanic"],
            "start": t["start"].isoformat() if t["start"] else None,
            "end": t["end"].isoformat() if t["end"] else None,
            "monthly_fee_inr": t["monthly_fee"],
            "threshold_pct": t["threshold_pct"],
            "shelf_share_pct": t["shelf_share_pct"],
            "promo_code": t["promo_code"],
            "quotes": {FORM_NAME.get(k, k): v for k, v in t["quotes"].items()},
        }
        return json.dumps(form)

    return answer


def pick_from_text(world: rm.World, candidates: list[str], reference: str) -> list[str]:
    codes = {a["agreement_id"]: a["promo_code"] for a in world.agreements}
    text = squash(reference)
    return [
        c for c in candidates if squash(c) in text or squash(codes.get(c, "~")) in text
    ]


def refs_fake(world: rm.World) -> Any:
    def answer(sent: list[Message]) -> str:
        user = sent[1].content
        info = json.loads(user.split("\n\n<reference")[0])
        reference = re.split(r"<reference[^>]*>\n", user)[1].split("\n</reference>")[0]
        ids = pick_from_text(world, [c["id"] for c in info["candidates"]], reference)
        return json.dumps({"agreement_ids": ids, "quote": reference, "reason": "named"})

    return answer


def agent_fake(world: rm.World) -> Any:
    def answer(sent: list[Message]) -> str:
        user = sent[1].content
        candidates = json.loads(
            re.search(r"Match candidates: (\[.*?\])", user).group(1).replace("'", '"')  # type: ignore[union-attr]
        )
        reference = user.split("<reference>\n")[1].split("\n</reference>")[0]
        ids = pick_from_text(world, candidates, reference)
        return reply(
            "final_answer",
            decision="resolve",
            reason="named",
            agreement_ids=ids,
            quote=reference,
        )

    return answer


def test_extract_check_reads_files_like_the_rules_and_reports_per_field(
    world: rm.World,
) -> None:
    model = FakeModel([extract_fake(world)] * 6)
    r = rm.run_extract(world, model, 6)
    assert r["files"] == 6 and r["needs_review"] == 0 and r["spurious_terms"] == 0
    assert r["calls"] == 6
    assert r["per_field"] and all(ok == n for ok, n in r["per_field"].values())


def test_extract_check_counts_a_wrong_field(world: rm.World) -> None:
    good = extract_fake(world)

    def wrong_fee(sent: list[Message]) -> str:
        form = json.loads(good(sent))
        if form["monthly_fee_inr"] is not None:
            form["monthly_fee_inr"] += 500
        return json.dumps(form)

    r = rm.run_extract(world, FakeModel([wrong_fee] * 3), 3)
    ok, n = r["per_field"]["monthly_fee"]
    assert n > 0 and ok < n
    assert r["per_field"]["start"][0] == r["per_field"]["start"][1]


def test_forced_cases_are_unclear_with_the_truth_and_one_decoy(
    world: rm.World,
) -> None:
    cases = rm.forced_cases(world, 8)
    assert len(cases) == 8
    for c in cases:
        m = c["match"]
        assert m["unclear"] and m["agreement_ids"] == [] and m["method"] == "none"
        assert set(c["truth"]) <= set(m["candidates"])
        assert len(m["candidates"]) == len(c["truth"]) + 1


def test_refs_check_scores_right_wrong_and_unresolved(world: rm.World) -> None:
    cases = rm.forced_cases(world, 5)
    r = rm.run_refs(world, FakeModel([refs_fake(world)] * 5), cases)
    assert (r["cases"], r["right"], r["wrong"], r["unresolved"]) == (5, 5, 0, 0)
    never = json.dumps({"agreement_ids": [], "quote": "", "reason": "no"})
    r = rm.run_refs(world, FakeModel([never] * 5), cases)
    assert (r["right"], r["unresolved"]) == (0, 5)


def test_agent_check_settles_forced_cases(world: rm.World) -> None:
    cases = rm.forced_cases(world, 5)
    r = rm.run_agent(world, FakeModel([agent_fake(world)] * 5), cases)
    assert (r["cases"], r["right"], r["wrong"]) == (5, 5, 0)
    assert r["handoffs"] == {} and r["calls"] == 5


def test_agent_check_reports_handoff_reasons(world: rm.World) -> None:
    cases = rm.forced_cases(world, 3)
    r = rm.run_agent(world, FakeModel([]), cases)
    assert r["handoffs"] == {"MODEL_ERROR": 3} and r["unresolved"] == 3


def test_plan_counts_calls_without_a_model(world: rm.World) -> None:
    text = "\n".join(rm.plan(world, ["extract", "refs", "agent"], 5))
    assert "no model is called" in text
    assert "extract: 5 files, 5 to 15 calls" in text
    assert "refs: 5 forced cases" in text and "agent: 5 forced cases" in text


def test_the_report_names_each_check(world: rm.World) -> None:
    results = {
        "extract": rm.run_extract(world, FakeModel([extract_fake(world)] * 2), 2),
        "refs": rm.run_refs(
            world, FakeModel([refs_fake(world)] * 2), rm.forced_cases(world, 2)
        ),
    }
    text = "\n".join(rm.format_report("fake:test", results))
    assert "# Real-model run: fake:test" in text
    assert "| monthly_fee |" in text and "2 forced cases: 2 right" in text


def test_without_a_model_the_command_stops_and_says_why(
    data_dir: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MODEL_PROVIDER", "")
    monkeypatch.setattr(
        sys,
        "argv",
        ["real_model", "--data-dir", str(data_dir), "--check", "refs", "--limit", "2"],
    )
    with pytest.raises(SystemExit) as stop:
        rm.main()
    assert "no model" in str(stop.value)
