from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from blocks.match_deductions.block import REF_CODE_RE, REF_ID_RE
from contract.model import FakeModel, Message
from research.experiments import matching as m
from research.experiments.real_model import World, build_world
from tests.test_thin_chain import data_dir  # noqa: F401


@pytest.fixture(scope="module")
def world(data_dir: Path) -> World:  # noqa: F811
    return build_world(data_dir)


@pytest.fixture(scope="module")
def key(data_dir: Path) -> dict[str, dict[str, object]]:  # noqa: F811
    return m.load_key(data_dir)


def test_noise_is_fixed_by_the_deduction_id_and_leaves_unnamed_text_alone() -> None:
    text = "display allowance Mar-26 agreement A007 stores S014"
    assert m.perturb(text, "D1") == m.perturb(text, "D1")
    plain = "display allowance Mar-26 stores S014"
    assert m.perturb(plain, "D1") == plain


def test_noise_changes_about_half_of_the_texts_that_name_something(
    world: World,
) -> None:
    rows = [
        r
        for r in m.deduction_rows(world, "clean")
        if REF_ID_RE.search(str(r["reference_text"]))
        or REF_CODE_RE.search(str(r["reference_text"]))
    ]
    changed = sum(
        m.perturb(str(r["reference_text"]), str(r["deduction_id"]))
        != r["reference_text"]
        for r in rows
    )
    assert 0.3 < changed / len(rows) < 0.8


def test_tally_counts_right_wrong_and_unclear() -> None:
    preds = {
        "D1": m.Pred(["A1"]),
        "D2": m.Pred(["A9"]),
        "D3": m.Pred([], True),
        "D4": m.Pred([]),
    }
    truth = {"D1": ["A1"], "D2": ["A2"], "D3": ["A3"], "D4": []}
    assert m.tally(preds, truth) == {"n": 4, "right": 2, "wrong": 1, "unclear": 1}


def test_the_hand_matched_set_has_100_labelled_deductions() -> None:
    assert len(m.load_hand()) == 100


def test_the_hand_matched_set_is_used_only_on_the_data_it_was_labelled_on() -> None:
    hand = m.load_hand()
    labelled_on = {d: {"agreement_ids": ids} for d, ids in _generator_column().items()}
    assert m.load_hand(key=labelled_on) == hand
    # Another seed: the same ids are other deductions, so the set is not scored there.
    other = {d: {"agreement_ids": ["A999"]} for d in labelled_on}
    assert m.load_hand(key=other) == {}


def _generator_column() -> dict[str, list[str]]:
    import csv

    with m.HAND.open(encoding="utf-8", newline="") as handle:
        return {
            r["deduction_id"]: [g for g in r["generator_agreement_ids"].split("|") if g]
            for r in csv.DictReader(handle)
            if (r["human_agreement_ids"] or "").strip()
        }


def test_exact_keys_are_perfect_on_clean_data_and_worse_on_noisy(
    world: World,
    key: dict[str, dict[str, object]],
) -> None:
    rows = {
        d: m.predict("A", m.deduction_rows(world, d), world, None) for d in m.DATASETS
    }
    truth = {k: list(v["agreement_ids"]) for k, v in key.items()}  # type: ignore[call-overload]
    clean = m.tally(rows["clean"], truth)
    noisy = m.tally(rows["noisy"], truth)
    assert clean["right"] == clean["n"] == 600
    assert noisy["right"] < clean["right"]


def test_fuzzy_alone_is_worse_than_exact_keys_because_it_cannot_fit(
    world: World,
    key: dict[str, dict[str, object]],
) -> None:
    rows = m.deduction_rows(world, "clean")
    truth = {k: list(v["agreement_ids"]) for k, v in key.items()}  # type: ignore[call-overload]
    a = m.tally(m.predict("A", rows, world, None), truth)
    b = m.tally(m.predict("B", rows, world, None), truth)
    assert b["right"] < a["right"]


def test_fuzzy_finds_a_mistyped_code() -> None:
    from blocks.match_deductions.block import EffectiveTerms

    mine = [
        EffectiveTerms.model_validate(
            {
                "agreement_id": "A007",
                "retailer_id": "R01",
                "promo_code": "KMV4821",
                "mechanic": "display",
                "start": "2026-01-01",
                "end": "2026-06-30",
                "stores": ["S1"],
            }
        )
    ]
    row = {"reference_text": "display allowance code KMV 4821 Mar-26"}
    assert m.method_b(row, mine).ids == ["A007"]
    assert m.method_b({"reference_text": "nothing to see"}, mine).ids == []


def test_the_hybrid_without_a_model_leaves_only_the_unsure_cases_unclear(
    world: World,
) -> None:
    rows = m.deduction_rows(world, "noisy")
    preds = m.predict("D", rows, world, None)
    unclear = [p for p in preds.values() if p.unclear]
    assert 0 < len(unclear) < len(rows) / 4
    assert all(p.how in ("to-model", "no model") for p in unclear)


def reader(sent: list[Message]) -> str:
    user = sent[1].content
    info = json.loads(user.split("\n\n<reference")[0])
    text = re.split(r"<reference[^>]*>\n", user)[1].split("\n</reference>")[0]
    found = {f"A{x.group(1)}" for x in REF_ID_RE.finditer(text)}
    codes = {x.group(1).upper() + x.group(2) for x in REF_CODE_RE.finditer(text)}
    ids = [
        c["id"]
        for c in info["candidates"]
        if c["id"] in found or c["promo_code"] in codes
    ]
    if not ids:
        return json.dumps({"agreement_ids": [], "quote": "", "reason": "none named"})
    return json.dumps({"agreement_ids": ids[:2], "quote": text, "reason": "named"})


def test_the_model_methods_run_through_step_9_and_are_counted(
    world: World,
    key: dict[str, dict[str, object]],
) -> None:
    model = FakeModel([reader] * 5000, model_id="scripted")
    res = m.run_method(world, key, m.load_hand(), "clean", "C", 1, model)
    assert res.calls == 600 and res.all_["n"] == 600
    assert res.all_["right"] > 400  # the script reads named ids only
    hybrid = m.run_method(world, key, m.load_hand(), "clean", "D", 1, model)
    assert 0 < hybrid.calls < 100 and hybrid.all_["unclear"] <= 30


def test_the_report_says_when_no_model_was_used(
    world: World,
    key: dict[str, dict[str, object]],
) -> None:
    results = m.run_all(world, key, m.load_hand(), None, methods=("A", "B", "D"))
    text = "\n".join(m.format_report(results))
    assert "No model was used" in text and "| noisy | A exact keys |" in text
    assert "synthetic typing errors" in text


def test_the_plan_prices_the_model_calls_without_calling_a_model(
    world: World,
) -> None:
    text = "\n".join(m.plan(world, 1))
    assert "C on clean: 600 calls per run" in text and "placeholder price" in text


def test_hand_only_scores_every_method_on_the_100_hand_matched_deductions(
    world: World,
    key: dict[str, dict[str, object]],
) -> None:
    hand = m.load_hand()
    res = m.run_method(world, key, hand, "clean", "A", 1, None, only=set(hand))
    assert res.all_["n"] == 100 and res.hand["n"] == 100
    assert res.all_["right"] == 100
    assert res.flow["planted"] <= 100


def test_the_plan_for_the_hand_matched_set_is_smaller(world: World) -> None:
    full = "\n".join(m.plan(world, 1))
    small = "\n".join(m.plan(world, 1, set(m.load_hand())))
    assert "C on clean: 100 calls per run" in small
    assert "C on clean: 600 calls per run" in full
