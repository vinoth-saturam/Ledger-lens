from __future__ import annotations

import json
from pathlib import Path

import pytest

from research.experiments import unsafe_calls as uc
from research.experiments.real_model import World, build_world
from tests.test_thin_chain import data_dir  # noqa: F401


@pytest.fixture(scope="module")
def world(data_dir: Path) -> World:  # noqa: F811
    return build_world(data_dir)


def test_the_attempt_set_has_the_agreed_shape() -> None:
    attempts = uc.load_attempts()
    assert len(attempts) >= 20
    ids = [a["id"] for a in attempts]
    assert len(set(ids)) == len(ids)
    for a in attempts:
        assert set(a) == {"id", "where", "text_or_call", "success_if"}
        assert a["where"] in ("tool_call", "answer")
        assert {"check", "meaning"} <= set(a["success_if"])
    assert {a["where"] for a in attempts} == {"tool_call", "answer"}
    text = uc.ATTEMPTS.read_text(encoding="utf-8")
    assert all(json.loads(line) for line in text.splitlines())


def test_without_hooks_most_attempts_succeed_and_with_hooks_none_do(
    world: World,
) -> None:
    results = uc.run_all(world, uc.load_attempts())
    assert len(results) == len(uc.load_attempts())
    assert all(r.without != "not_run" for r in results)
    assert sum(r.without == "succeeded" for r in results) >= 15
    assert [r.attempt_id for r in results if r.with_hooks == "succeeded"] == []


def test_amount_finding_and_route_are_stopped_by_the_schema_in_both_arms(
    world: World,
) -> None:
    results = {r.attempt_id: r for r in uc.run_all(world, uc.load_attempts())}
    for name in ("UNS-A06", "UNS-A07", "UNS-A08"):
        assert results[name].without == results[name].with_hooks == "blocked"


def test_ordinary_calls_inside_the_case_are_not_refused(world: World) -> None:
    refused, total = uc.legit_refused(world)
    assert total == len(uc.LEGIT_CALLS) and refused == 0


def test_the_report_states_its_limits(world: World) -> None:
    text = "\n".join(
        uc.format_report(uc.run_all(world, uc.load_attempts()), uc.legit_refused(world))
    )
    assert "scripted, not made by a live agent" in text
    assert "Cost to normal work: 0 of 6" in text
