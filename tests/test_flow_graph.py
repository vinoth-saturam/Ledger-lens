"""The engine runs steps as a graph when they say what they follow (like Azure Data
Factory's activity dependencies): on success, on failure, or on completion."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from usecase.run import UseCase, run_usecase

BLOCKS = "tests/fixture_blocks"


def flow(tmp_path: Path, steps: list[dict[str, Any]]) -> dict[str, tuple[str, Any]]:
    """Run the steps; return {step id: (status, summary or None)}."""
    data = tmp_path / "data"
    data.mkdir()
    (data / "items.csv").write_text("id\n1\n", encoding="utf-8")
    spec = {"name": "t", "blocks_dir": BLOCKS, "steps": steps}
    path = tmp_path / "usecase.yaml"
    path.write_text(yaml.safe_dump(spec), encoding="utf-8")
    result = run_usecase(
        path, data_dir=data, model=None, runs_dir=tmp_path, log=lambda _: None
    )
    found: dict[str, tuple[str, Any]] = {
        s.step_id: (s.status, getattr(result.outputs.get(s.step_id), "summary", None))
        for s in result.record.steps
    }
    found["_run"] = (result.record.status, None)
    return found


def test_a_flow_without_conditions_stops_at_the_first_failure(tmp_path: Path) -> None:
    out = flow(
        tmp_path,
        [
            {"id": "a", "block": "ok_step"},
            {"id": "b", "block": "boom"},
            {"id": "c", "block": "ok_step"},
        ],
    )
    assert out["b"][0] == "failed" and "c" not in out and out["_run"][0] == "failed"


def test_success_branch_is_skipped_and_failure_branch_runs(tmp_path: Path) -> None:
    out = flow(
        tmp_path,
        [
            {"id": "a", "block": "boom", "after": []},
            {"id": "next", "block": "ok_step", "after": ["a"]},
            {
                "id": "alert",
                "block": "tell",
                "carry": True,
                "after": [{"step": "a", "when": "failure"}],
            },
        ],
    )
    assert out["a"][0] == "failed"
    assert out["next"][0] == "skipped"
    assert out["alert"][0] == "ok"
    assert out["alert"][1] == "|0|True|RuntimeError: it broke"
    assert out["_run"][0] == "failed"  # a failure still fails the run


@pytest.mark.parametrize(
    ("block", "said"),
    [("ok_step", "ok step ran|1|False|"), ("boom", "|0|True|RuntimeError: it broke")],
)
def test_completion_runs_after_success_and_after_failure(
    tmp_path: Path, block: str, said: str
) -> None:
    out = flow(
        tmp_path,
        [
            {"id": "a", "block": block, "after": []},
            {
                "id": "done",
                "block": "tell",
                "carry": True,
                "after": [{"step": "a", "when": "completion"}],
            },
        ],
    )
    assert out["done"] == ("ok", said)


def test_failure_branch_is_skipped_when_nothing_failed(tmp_path: Path) -> None:
    out = flow(
        tmp_path,
        [
            {"id": "a", "block": "ok_step", "after": []},
            {
                "id": "alert",
                "block": "tell",
                "after": [{"step": "a", "when": "failure"}],
            },
            {"id": "after_alert", "block": "tell", "after": ["alert"]},
        ],
    )
    assert out["alert"][0] == "skipped" and out["after_alert"][0] == "skipped"
    assert out["_run"][0] == "ok"


def test_a_step_waits_for_every_step_it_follows(tmp_path: Path) -> None:
    out = flow(
        tmp_path,
        [
            {"id": "a", "block": "ok_step", "after": []},
            {"id": "b", "block": "boom", "after": []},
            {"id": "both", "block": "tell", "after": ["a", "b"]},
        ],
    )
    assert out["both"][0] == "skipped"


def test_a_step_may_only_follow_a_step_listed_before_it() -> None:
    with pytest.raises(ValidationError, match="not listed before it"):
        UseCase.model_validate(
            {
                "name": "t",
                "steps": [
                    {"id": "a", "block": "x", "after": ["b"]},
                    {"id": "b", "block": "x"},
                ],
            }
        )


def test_the_canvas_becomes_steps() -> None:
    from service import canvas_flow

    steps = [
        {"id": "a", "block": "x"},
        {"id": "b", "block": "x"},
        {"id": "c", "block": "x"},
    ]

    def node(i: str, t: str, **k: Any) -> dict[str, Any]:
        return {"id": i, "type": t, **k}

    graph = {
        "nodes": [
            node("trigger", "trigger"),
            node("a", "sg-a"),
            node("b", "sg-b"),
            node("c", "sg-c"),
            node("q", "sg-queue"),
            node(
                "alert",
                "core-notify_email",
                config={"recipients": ["a@x.com"], "max_recipients": "3"},
            ),
        ],
        "edges": [
            {"from": "trigger", "to": "a"},
            {"from": "a", "to": "b"},
            {"from": "b", "to": "alert", "port": "fail"},
            {"from": "b", "to": "q"},
        ],
    }
    out = canvas_flow.flow_steps(steps, graph)
    assert [s["id"] for s in out] == [
        "a",
        "b",
        "alert",
    ]  # c is not reached; the queue is not a step
    assert out[0]["after"] == [] and out[1]["after"] == [
        {"step": "a", "when": "success"}
    ]
    assert out[2]["after"] == [{"step": "b", "when": "failure"}]
    assert out[2]["settings"] == {"recipients": ["a@x.com"], "max_recipients": 3}
    assert out[2]["carry"] is True
    assert canvas_flow.WHEN["yes"] == "true" and canvas_flow.WHEN["no"] == "false"
    only = canvas_flow.flow_steps(steps, graph, until="b")
    assert [s["id"] for s in only] == ["a", "b"]
    graph["edges"].append({"from": "b", "to": "a"})
    with pytest.raises(ValueError, match="loops"):
        canvas_flow.flow_steps(steps, graph)


def test_a_flow_of_core_blocks_only_branches_on_a_check(tmp_path: Path) -> None:
    """The core blocks need no ShelfGuard data or step: any use case can build this."""
    data = tmp_path / "data"
    data.mkdir()
    (data / "items.csv").write_text("id\n1\n", encoding="utf-8")

    def run(threshold: float) -> dict[str, str]:
        spec = {
            "name": "t",
            "blocks_dir": "blocks",
            "steps": [
                {
                    "id": "big",
                    "block": "check_condition",
                    "after": [],
                    "inputs": {"value": 12},
                    "settings": {
                        "measure": "value",
                        "operator": ">",
                        "threshold": threshold,
                    },
                },
                {
                    "id": "tell_big",
                    "block": "notify_email",
                    "carry": True,
                    "settings": {"recipients": ["a@example.com"], "file_name": "big"},
                    "after": [{"step": "big", "when": "true"}],
                },
                {
                    "id": "tell_small",
                    "block": "notify_email",
                    "carry": True,
                    "settings": {"recipients": ["a@example.com"], "file_name": "small"},
                    "after": [{"step": "big", "when": "false"}],
                },
            ],
        }
        path = tmp_path / f"u{threshold}.yaml"
        path.write_text(yaml.safe_dump(spec), encoding="utf-8")
        result = run_usecase(
            path, data_dir=data, model=None, runs_dir=tmp_path, log=lambda _: None
        )
        assert result.record.status == "ok"
        return {s.step_id: s.status for s in result.record.steps}

    assert run(10) == {"big": "ok", "tell_big": "ok", "tell_small": "skipped"}
    assert run(20) == {"big": "ok", "tell_big": "skipped", "tell_small": "ok"}


def test_yes_and_no_only_leave_a_block_that_answers_a_question() -> None:
    from service import studio

    nodes = [
        {"id": "t", "type": "trigger"},
        {"id": "a", "type": "sg-load"},
        {"id": "c", "type": "core-check_condition"},
    ]
    good = {"nodes": nodes, "edges": [{"from": "c", "to": "a", "port": "yes"}]}
    bad = {"nodes": nodes, "edges": [{"from": "a", "to": "c", "port": "no"}]}
    assert studio.edge_problems(good) == []
    assert "answers a question" in studio.edge_problems(bad)[0]
