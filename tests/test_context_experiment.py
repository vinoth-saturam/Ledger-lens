from __future__ import annotations

from pathlib import Path

import pytest

from contract.model import FakeModel
from research.experiments import context as ctx
from research.experiments.real_model import World, build_world, forced_cases
from tests.test_thin_chain import data_dir  # noqa: F401


@pytest.fixture(scope="module")
def world(data_dir: Path) -> World:  # noqa: F811
    return build_world(data_dir)


def test_there_are_three_arms_and_the_scripted_run_measures_only_the_context(
    world: World,
) -> None:
    results = ctx.run_scripted(world, 4)
    assert [r.arm for r in results] == ["upfront", "ondemand", "compact"]
    assert all(r.cases == 4 and r.right is None for r in results)
    assert all(r.input_tokens > 0 and r.cost_usd > 0 for r in results)


def test_the_whole_case_file_up_front_sends_more_per_call_than_the_brief(
    world: World,
) -> None:
    by = {r.arm: r for r in ctx.run_scripted(world, 4)}
    per_call = {a: r.input_tokens / r.calls for a, r in by.items()}
    assert per_call["upfront"] > per_call["ondemand"]


def test_compacting_older_results_sends_fewer_tokens_than_keeping_them(
    world: World,
) -> None:
    by = {r.arm: r for r in ctx.run_scripted(world, 4)}
    assert by["compact"].calls == by["ondemand"].calls
    assert by["compact"].input_tokens < by["ondemand"].input_tokens
    assert by["compact"].output_tokens == by["ondemand"].output_tokens


def test_a_model_that_answers_right_scores_right_in_every_arm(world: World) -> None:
    cases = forced_cases(world, 3)
    for arm in ctx.ARMS:
        model = FakeModel(ctx.script(world, cases, arm), model_id="scripted")
        r = ctx.run_arm(world, cases, arm, model, scripted=False)
        assert (r.right, r.wrong, r.unresolved) == (3, 0, 0)


def test_the_report_says_accuracy_is_not_measured_offline(world: World) -> None:
    text = "\n".join(ctx.format_report(ctx.run_scripted(world, 3)))
    assert "not measured" in text and "--live" in text
    assert "| ondemand |" in text and "1.00x" in text
