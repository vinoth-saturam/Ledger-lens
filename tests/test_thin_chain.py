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
STEPS = [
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
        "id": "route",
        "block": "route_by_limits",
        "inputs": {"findings": "$verify.findings"},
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
