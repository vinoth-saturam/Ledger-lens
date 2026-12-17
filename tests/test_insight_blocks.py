"""The four insight blocks share one SQL guard (copied, not imported) and run as a chain."""

from __future__ import annotations

import json
from pathlib import Path

import yaml

from tests.test_thin_chain import data_dir  # noqa: F401  (fixture)
from usecase.run import ROOT, run_usecase

BLOCKS = (
    "build_semantic_layer",
    "propose_kpis",
    "compute_approved_kpis",
    "recommend_actions_agent",
)


def test_the_sql_guard_is_the_same_in_every_block() -> None:
    texts = {(ROOT / "blocks" / b / "sqlguard.py").read_text("utf-8") for b in BLOCKS}
    assert len(texts) == 1, (
        "sqlguard.py differs between blocks: copy one over the others"
    )


def test_the_insight_steps_follow_the_kpis_step() -> None:
    steps = yaml.safe_load((ROOT / "usecase" / "insights.yaml").read_text("utf-8"))[
        "steps"
    ]
    assert [s["block"] for s in steps] == list(BLOCKS)
    assert steps[0]["inputs"] == {"tables": "$kpis.tables"}


def test_the_chain_runs_after_the_evaluated_pipeline(
    data_dir: Path,  # noqa: F811
    tmp_path: Path,
) -> None:
    spec = yaml.safe_load((ROOT / "usecase" / "usecase.yaml").read_text("utf-8"))
    spec["steps"] += yaml.safe_load(
        (ROOT / "usecase" / "insights.yaml").read_text("utf-8")
    )["steps"]
    spec["outbox"] = str(tmp_path / "outbox")
    path = tmp_path / "usecase.yaml"
    path.write_text(yaml.safe_dump(spec), encoding="utf-8")
    approved = json.dumps(
        {
            "id": "deducted",
            "name": "Deducted",
            "business_area": "A",
            "subject_area": "B",
            "unit": "INR",
            "sql": "SELECT sum(amount) AS value FROM clean.deductions",
        }
    )
    result = run_usecase(
        path,
        data_dir=data_dir,
        dry_run=True,
        approve="ask",
        ask=lambda _: "n",
        overrides={"approved": {"approved": [approved]}},
        runs_dir=tmp_path / "runs",
        log=lambda _: None,
    )
    assert result.record.status == "ok" and len(result.record.steps) == 31
    assert result.outputs["semantic"].entities >= 8  # type: ignore[attr-defined]
    assert result.outputs["proposals"].proposals  # type: ignore[attr-defined]
    assert [c.id for c in result.outputs["approved"].computed] == ["deducted"]  # type: ignore[attr-defined]
    advice = result.outputs["recommend"].areas  # type: ignore[attr-defined]
    assert advice and {i.kind for i in advice[0].items} == {"data", "general"}
