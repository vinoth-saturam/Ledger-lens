"""The thin agreement and matching chain, wired through the real runner on seed-42 data."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

from blocks.classify_rep_notes.block import ClassifyRepNotes, ClassifyRepNotesInput
from blocks.compute_compliance_kpis.block import (
    ComputeComplianceKpis,
    ComputeComplianceKpisInput,
)
from blocks.consolidate_amendments.block import (
    ConsolidateAmendments,
    ConsolidateAmendmentsInput,
)
from blocks.load_tables.block import LoadTables, LoadTablesInput
from blocks.parse_agreement_terms.block import (
    ParseAgreementTerms,
    ParseAgreementTermsInput,
)
from contract.block import make_context
from contract.graph import Graph, GraphFile
from contract.store import Store
from tests.test_data_generator import helper
from usecase.run import run_usecase

ROOT = Path(__file__).resolve().parents[1]
STEPS: list[dict[str, Any]] = [
    {"id": "load", "block": "load_tables"},
    {"id": "parse", "block": "parse_agreement_terms"},
    {
        "id": "extract",
        "block": "extract_agreement_terms",
        "inputs": {"terms": "$parse.terms", "unparsed": "$parse.unparsed"},
    },
    {
        "id": "agreements",
        "block": "consolidate_amendments",
        "inputs": {"terms": "$extract.terms"},
    },
    {
        "id": "match",
        "block": "match_deductions",
        "inputs": {
            "agreements": "$agreements.agreements",
            "unreadable": "$agreements.unreadable",
        },
    },
    {
        "id": "graph",
        "block": "build_graph",
        "inputs": {"agreements": "$agreements.agreements"},
    },
    {"id": "notes", "block": "classify_rep_notes"},
    {
        "id": "kpis",
        "block": "compute_compliance_kpis",
        "inputs": {
            "agreements": "$agreements.agreements",
            "note_flags": "$notes.note_flags",
        },
    },
    {
        "id": "refs",
        "block": "read_deduction_references",
        "inputs": {"matches": "$match.matches", "agreements": "$agreements.agreements"},
    },
    {
        "id": "rules",
        "block": "apply_finding_rules",
        "inputs": {"matches": "$refs.matches", "agreements": "$agreements.agreements"},
    },
    {
        "id": "agent",
        "block": "review_unclear_cases",
        "inputs": {
            "findings": "$rules.findings",
            "matches": "$refs.matches",
            "agreements": "$agreements.agreements",
            "graph": "$graph.graph",
        },
    },
    {
        "id": "final",
        "block": "apply_finding_rules",
        "inputs": {
            "matches": "$agent.matches",
            "agreements": "$agreements.agreements",
            "store_overrides": "$agent.store_overrides",
            "handoffs": "$agent.handoffs",
            "resolved": "$agent.resolved",
        },
    },
    {
        "id": "verify",
        "block": "verify_evidence",
        "inputs": {
            "findings": "$final.findings",
            "agreements": "$agreements.agreements",
        },
    },
    {
        "id": "selfcheck",
        "block": "self_check_findings",
        "inputs": {
            "findings": "$verify.findings",
            "agreements": "$agreements.agreements",
        },
    },
    {
        "id": "route",
        "block": "route_by_limits",
        "inputs": {"findings": "$selfcheck.findings"},
    },
    {
        "id": "cap",
        "block": "cap_filings_per_run",
        "inputs": {"records": "$route.records"},
    },
    {
        "id": "file",
        "block": "file_disputes",
        "inputs": {
            "records": "$cap.records",
            "agreements": "$agreements.agreements",
        },
    },
    {
        "id": "rollback",
        "block": "record_dispute_rollback",
        "inputs": {"filed": "$file.filed"},
    },
    {
        "id": "outcomes",
        "block": "record_dispute_outcomes",
        "inputs": {"records": "$cap.records", "filed": "$file.filed"},
    },
    {
        "id": "forecast",
        "block": "forecast_recovery",
        "inputs": {
            "records": "$cap.records",
            "agreements": "$agreements.agreements",
        },
    },
    {
        "id": "roi",
        "block": "estimate_promo_roi",
        "inputs": {
            "agreements": "$agreements.agreements",
            "tables": "$kpis.tables",
        },
    },
    {
        "id": "anomaly",
        "block": "detect_deduction_anomalies",
        "inputs": {"records": "$cap.records"},
    },
    {
        "id": "visitplan",
        "block": "plan_store_visits",
        "inputs": {
            "records": "$cap.records",
            "agreements": "$agreements.agreements",
            "tables": "$kpis.tables",
        },
    },
    {
        "id": "score",
        "block": "score_recovery",
        "inputs": {"records": "$cap.records"},
    },
    {
        "id": "opportunities",
        "block": "rank_revenue_opportunities",
        "inputs": {
            "scores": "$score.scores",
            "plans": "$visitplan.plans",
            "anomalies": "$anomaly.anomalies",
            "estimates": "$roi.estimates",
        },
    },
    {
        "id": "reorder",
        "block": "propose_promo_reorder",
        "inputs": {
            "agreements": "$agreements.agreements",
            "estimates": "$roi.estimates",
        },
    },
    {
        "id": "passthrough",
        "block": "estimate_promo_pass_through",
        "inputs": {
            "agreements": "$agreements.agreements",
            "tables": "$kpis.tables",
        },
    },
]


@pytest.fixture(scope="module")
def data_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    spec = importlib.util.spec_from_file_location(
        "gen_main", ROOT / "data" / "generate.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(ROOT / "data"))
    spec.loader.exec_module(module)
    out = tmp_path_factory.mktemp("thin_chain")
    module.generate(42, out)
    return out


def test_matches_for_all_600_deductions_equal_the_answer_key(
    data_dir: Path, tmp_path: Path
) -> None:
    usecase = {
        "name": "thin-chain",
        "outbox": str(tmp_path / "outbox"),
        "steps": STEPS,
    }
    path = tmp_path / "usecase.yaml"
    path.write_text(yaml.safe_dump(usecase), encoding="utf-8")
    result = run_usecase(
        path,
        data_dir=data_dir,
        model=None,
        unattended=True,
        write_record=False,
        log=lambda _line: None,
    )
    assert result.record.status == "ok", result.record.error
    matches = result.outputs["refs"].model_dump()["matches"]
    assert len(matches) == 600
    key = json.loads(
        (data_dir / "_key" / "answer_key.json").read_text(encoding="utf-8")
    )
    expected = {
        r["deduction_id"]: r["agreement_ids"] for r in key["records"]["deductions"]
    }
    wrong = [
        m["deduction_id"]
        for m in matches
        if sorted(m["agreement_ids"]) != expected[m["deduction_id"]]
    ]
    assert wrong == []
    assert not any(m["unclear"] for m in matches)

    findings = result.outputs["rules"].model_dump()["findings"]
    assert len(findings) == 600
    want = {r["deduction_id"]: r for r in key["records"]["deductions"]}
    for f in findings:
        k = want[f["deduction_id"]]
        got = (
            sorted(f["agreement_ids"]),
            f["finding"],
            f["reason"],
            f["disputable_amount"],
        )
        assert got == (
            k["agreement_ids"],
            k["finding"],
            k["reason"],
            k["disputable_amount"],
        ), f["deduction_id"]


def test_our_own_citations_all_pass_the_evidence_check(
    data_dir: Path, tmp_path: Path
) -> None:
    path = tmp_path / "usecase.yaml"
    path.write_text(
        yaml.safe_dump(
            {"name": "verify", "outbox": str(tmp_path / "o"), "steps": STEPS}
        ),
        encoding="utf-8",
    )
    result = run_usecase(
        path,
        data_dir=data_dir,
        model=None,
        unattended=True,
        write_record=False,
        log=lambda _l: None,
    )
    assert result.record.status == "ok", result.record.error
    out = result.outputs["verify"].model_dump()
    assert out["failed"] == 0 and len(out["findings"]) == 600


def test_routes_file_only_invalid_and_partial_within_the_limit(
    data_dir: Path, tmp_path: Path
) -> None:
    path = tmp_path / "usecase.yaml"
    path.write_text(
        yaml.safe_dump(
            {"name": "route", "outbox": str(tmp_path / "o"), "steps": STEPS}
        ),
        encoding="utf-8",
    )
    result = run_usecase(
        path,
        data_dir=data_dir,
        model=None,
        unattended=True,
        write_record=False,
        log=lambda _l: None,
    )
    assert result.record.status == "ok", result.record.error
    records = result.outputs["route"].model_dump()["records"]
    key = json.loads(
        (data_dir / "_key" / "answer_key.json").read_text(encoding="utf-8")
    )
    want = {r["deduction_id"]: r for r in key["records"]["deductions"]}
    assert len(records) == 600
    for r in records:
        k = want[r["deduction_id"]]
        should_file = (
            k["finding"] in ("invalid", "partial") and k["disputable_amount"] <= 200000
        )
        assert (r["route"] == "auto_filed") == should_file, r["deduction_id"]
        if k["finding"] == "valid":
            assert r["route"] == "none"  # zero valid deductions filed
        if r["route"] == "auto_filed":
            assert r["exception"] is None and r["evidence"]


def test_compliance_kpis_equal_the_oracle_for_every_in_date_agreement_check(
    data_dir: Path,
) -> None:
    """Visited and complying store counts per agreement and month, as the oracle derives them."""
    oracle = helper("oracle")
    store = Store()
    store.load_dir(data_dir)

    def run(block: Any, inputs: Any) -> Any:
        return block().run(inputs, make_context(store=store)).output.model_dump()

    run(LoadTables, LoadTablesInput())
    parsed = run(ParseAgreementTerms, ParseAgreementTermsInput())
    agreements = run(
        ConsolidateAmendments, ConsolidateAmendmentsInput(terms=parsed["terms"])
    )["agreements"]
    flags = run(ClassifyRepNotes, ClassifyRepNotesInput())["note_flags"]
    run(
        ComputeComplianceKpis,
        ComputeComplianceKpisInput(agreements=agreements, note_flags=flags),
    )
    rows = {
        (r["agreement_id"], r["month"]): r
        for r in store.query("SELECT * FROM kpi.agreement_month_compliance")
    }
    world = oracle.load_world(data_dir)
    results = oracle.evaluate(world, "eff")
    checked = 0
    for ded in world.deductions:
        for chk in results[ded["deduction_id"]].checks:
            if not chk.in_dates:
                continue  # rule 3 decides first; compliance is not needed
            row = rows[(chk.aid, ded["period_start"][:7])]
            assert (row["stores_visited"], row["stores_complying"]) == (
                chk.visited,
                chk.complying,
            ), (ded["deduction_id"], chk.aid)
            checked += 1
    assert checked > 500


def run_chain(
    data_dir: Path,
    tmp_path: Path,
    *,
    dry_run: bool,
    settings: dict[str, Any] | None = None,
) -> Any:
    steps: list[dict[str, Any]] = [dict(step) for step in STEPS]
    if settings:
        for step in steps:
            if step["id"] in settings:
                step["settings"] = settings[str(step["id"])]
    path = tmp_path / "usecase.yaml"
    path.write_text(
        yaml.safe_dump(
            {"name": "full", "outbox": str(tmp_path / "outbox"), "steps": steps}
        ),
        encoding="utf-8",
    )
    return run_usecase(
        path,
        data_dir=data_dir,
        model=None,
        dry_run=dry_run,
        approve="auto",
        unattended=dry_run,
        write_record=False,
        log=lambda _l: None,
    )


def test_a_dry_run_plans_every_pack_and_writes_nothing(
    data_dir: Path, tmp_path: Path
) -> None:
    result = run_chain(data_dir, tmp_path, dry_run=True)
    assert result.record.status == "ok", result.record.error
    assert not (tmp_path / "outbox").exists()
    filed = result.outputs["file"].model_dump()["filed"]
    assert (
        len(filed) > 100
    )  # the planted invalid and partial deductions within the limit
    assert len(result.outputs["rollback"].model_dump()["rollback"]) == len(filed)
    assert "filed" in result.outputs["outcomes"].model_dump()["summary"]


def test_a_live_run_writes_one_pack_per_filing_and_the_three_files(
    data_dir: Path, tmp_path: Path
) -> None:
    result = run_chain(data_dir, tmp_path, dry_run=False)
    assert result.record.status == "ok", result.record.error
    filed = result.outputs["file"].model_dump()["filed"]
    names = sorted(p.name for p in (tmp_path / "outbox").iterdir())
    packs = [n for n in names if n.startswith("dispute_")]
    assert len(packs) == len(filed) > 100
    assert {"analyst_queue.csv", "rollback.csv", "ledger.csv"} <= set(names)
    assert len(names) == len(packs) + 3
    ledger = (
        (tmp_path / "outbox" / "ledger.csv").read_text(encoding="utf-8").splitlines()
    )
    assert len(ledger) - 1 == len(filed) + result.outputs["file"].model_dump()["queued"]


def test_a_cap_holds_the_newest_filings_for_the_analyst(
    data_dir: Path, tmp_path: Path
) -> None:
    result = run_chain(data_dir, tmp_path, dry_run=True, settings={"cap": {"cap": 10}})
    assert result.record.status == "ok", result.record.error
    assert len(result.outputs["file"].model_dump()["filed"]) == 10
    assert result.outputs["cap"].model_dump()["held"] > 0


def test_graph_links_every_agreement_to_its_stores_and_retailer(
    data_dir: Path, tmp_path: Path
) -> None:
    usecase = {"name": "graph", "outbox": str(tmp_path / "outbox"), "steps": STEPS}
    path = tmp_path / "usecase.yaml"
    path.write_text(yaml.safe_dump(usecase), encoding="utf-8")
    result = run_usecase(
        path,
        data_dir=data_dir,
        model=None,
        unattended=True,
        write_record=False,
        log=lambda _line: None,
    )
    assert result.record.status == "ok", result.record.error
    graph = Graph(
        GraphFile.model_validate(result.outputs["graph"].model_dump()["graph"])
    )
    agreements = result.outputs["agreements"].model_dump()["agreements"]
    assert len(graph.find("agreement")) == len(agreements) == 120
    for a in agreements:
        near = {n["id"] for n in graph.neighbors(a["agreement_id"])}
        assert a["retailer_id"] in near
        assert set(a["stores"]) <= near
        assert set(a["products"]) <= near
    store = agreements[0]["stores"][0]
    assert graph.path(store, agreements[0]["products"][0])


def test_agent_step_reports_the_unclear_count_and_the_second_rules_run_agrees(
    data_dir: Path, tmp_path: Path
) -> None:
    usecase = {"name": "agent", "outbox": str(tmp_path / "outbox"), "steps": STEPS}
    path = tmp_path / "usecase.yaml"
    path.write_text(yaml.safe_dump(usecase), encoding="utf-8")
    result = run_usecase(
        path,
        data_dir=data_dir,
        model=None,
        unattended=True,
        write_record=False,
        log=lambda _line: None,
    )
    assert result.record.status == "ok", result.record.error
    first = result.outputs["rules"].model_dump()
    agent = result.outputs["agent"].model_dump()
    # seed 42 follows the schema, so the rules leave nothing unclear
    assert agent["unclear"] == first["unclear"] == 0
    assert agent["resolved"] == [] and agent["handoffs"] == []
    assert "0 unclear cases" in agent["summary"]
    assert result.outputs["final"].model_dump()["findings"] == first["findings"]
