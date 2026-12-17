"""usecase/usecase.yaml wires every step of docs/INTERFACES.md section 5."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from tests.test_thin_chain import STEPS, data_dir  # noqa: F401  (fixture)
from usecase.run import ROOT, run_usecase

USECASE = ROOT / "usecase" / "usecase.yaml"


def load() -> dict[str, Any]:
    loaded = yaml.safe_load(USECASE.read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def test_the_file_has_the_twenty_five_steps_in_order() -> None:
    steps = load()["steps"]
    assert [s["block"] for s in steps] == [
        "load_tables",
        "parse_agreement_terms",
        "extract_agreement_terms",
        "consolidate_amendments",
        "build_graph",
        "classify_rep_notes",
        "compute_compliance_kpis",
        "match_deductions",
        "read_deduction_references",
        "apply_finding_rules",
        "review_unclear_cases",
        "apply_finding_rules",
        "verify_evidence",
        "self_check_findings",
        "route_by_limits",
        "cap_filings_per_run",
        "file_disputes",
        "record_dispute_rollback",
        "record_dispute_outcomes",
        "forecast_recovery",
        "estimate_promo_roi",
        "detect_deduction_anomalies",
        "plan_store_visits",
        "score_recovery",
        "rank_revenue_opportunities",
        "propose_promo_reorder",
        "estimate_promo_pass_through",
    ]


def test_it_wires_the_same_inputs_as_the_chain_test() -> None:
    """Same ids, blocks and inputs; the order may differ (the numbering follows the doc)."""

    def wiring(steps: list[dict[str, Any]]) -> dict[str, tuple[str, dict[str, Any]]]:
        return {s["id"]: (s["block"], s.get("inputs", {})) for s in steps}

    assert wiring(load()["steps"]) == wiring(STEPS)


def test_results_come_from_the_cap_step_and_the_cap_is_off() -> None:
    usecase = load()
    assert usecase["results"] == {"deductions": "$cap.records"}
    cap = next(s for s in usecase["steps"] if s["id"] == "cap")
    assert cap["settings"] == {"cap": None}
    assert not any(s.get("type") == "approval" for s in usecase["steps"])
    assert usecase["graph"] is None


def test_a_dry_run_on_seed_42_runs_every_step_and_writes_results(
    data_dir: Path,  # noqa: F811
    tmp_path: Path,
) -> None:
    results = tmp_path / "results.json"
    run = run_usecase(
        USECASE,
        data_dir=data_dir,
        model=None,
        unattended=True,
        write_record=False,
        results_out=results,
        log=lambda _line: None,
    )
    assert run.record.status == "ok", run.record.error
    assert len(run.record.steps) == 27
    assert run.results is not None and run.results.complete
    assert len(run.results.records["deductions"]) == 600
    assert not (ROOT / "outbox").exists() or not any(
        (ROOT / "outbox").glob("dispute_*")
    )
