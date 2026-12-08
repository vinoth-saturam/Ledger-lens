"""Run the model-backed steps on a real model, on seed-42-style data, and score them.

On data that follows the schema nothing is unclear and every agreement file parses by
rules, so a normal run makes no model calls. This harness forces the model steps to work:

    extract   every agreement file goes through the model (as if the rules had failed);
              the result is compared with what the rules parser read, field by field
    refs      deductions the rules matched by a named id or code are turned back into
              "unclear" matches with two candidates; step 9 must pick the right one
    agent     the same forced cases go to the agent (step 11)

Truth is the rules parser and the rules matcher, which equal the answer key on seed 42.
This script never reads _key/.

    python -m research.experiments.real_model --data-dir data/out --plan
    python -m research.experiments.real_model --data-dir data/out --check extract --limit 10
    python -m research.experiments.real_model --data-dir data/out --check refs agent --limit 20

`--plan` needs no model. Without it the model comes from .env (MODEL_PROVIDER, ...), the
spending cap is MODEL_BUDGET_USD, and the run stops when it is used up.
"""

from __future__ import annotations

import argparse
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from blocks.build_graph.block import BuildGraph, BuildGraphInput
from blocks.classify_rep_notes.block import ClassifyRepNotes, ClassifyRepNotesInput
from blocks.compute_compliance_kpis.block import (
    ComputeComplianceKpis,
    ComputeComplianceKpisInput,
)
from blocks.consolidate_amendments.block import (
    ConsolidateAmendments,
    ConsolidateAmendmentsInput,
)
from blocks.extract_agreement_terms.block import (
    ExtractAgreementTerms,
    ExtractAgreementTermsInput,
)
from blocks.load_tables.block import LoadTables, LoadTablesInput
from blocks.match_deductions.block import MatchDeductions, MatchDeductionsInput
from blocks.parse_agreement_terms.block import (
    ParseAgreementTerms,
    ParseAgreementTermsInput,
)
from blocks.read_deduction_references.block import (
    ReadDeductionReferences,
    ReadDeductionReferencesInput,
)
from blocks.review_unclear_cases.block import (
    ReviewUnclearCases,
    ReviewUnclearCasesInput,
)
from contract.block import make_context
from contract.model import Model, make_model
from contract.scoring import same_value
from contract.store import Store

ROOT = Path(__file__).resolve().parents[2]
CHECKS = ("extract", "refs", "agent")
COMPARED = (
    "retailer_id",
    "stores",
    "cluster",
    "products",
    "mechanic",
    "start",
    "end",
    "monthly_fee",
    "threshold_pct",
    "shelf_share_pct",
    "promo_code",
)
EXTRACT_REPAIRS = 2
REFS_ROUNDS = 2
AGENT_STEPS = 8


def load_dotenv(path: Path) -> None:
    """Put KEY=value lines of .env into the environment, without overriding it."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip())


@dataclass
class World:
    """Everything the rules chain produced, and the store it ran on."""

    store: Store
    terms: list[dict[str, Any]]
    agreements: list[dict[str, Any]]
    graph: dict[str, Any]
    matches: list[dict[str, Any]]


def build_world(data_dir: Path) -> World:
    store = Store()
    store.load_dir(data_dir)

    def run(block: Any, inputs: Any) -> Any:
        return block().run(inputs, make_context(store=store)).output.model_dump()

    run(LoadTables, LoadTablesInput())
    parsed = run(ParseAgreementTerms, ParseAgreementTermsInput())
    agreements = run(
        ConsolidateAmendments, ConsolidateAmendmentsInput(terms=parsed["terms"])
    )
    graph = run(BuildGraph, BuildGraphInput(agreements=agreements["agreements"]))
    flags = run(ClassifyRepNotes, ClassifyRepNotesInput())["note_flags"]
    run(
        ComputeComplianceKpis,
        ComputeComplianceKpisInput(
            agreements=agreements["agreements"], note_flags=flags
        ),
    )
    matches = run(
        MatchDeductions,
        MatchDeductionsInput(
            agreements=agreements["agreements"], unreadable=agreements["unreadable"]
        ),
    )["matches"]
    return World(
        store, parsed["terms"], agreements["agreements"], graph["graph"], matches
    )


def forced_cases(world: World, limit: int) -> list[dict[str, Any]]:
    """Named deductions turned back into unclear matches: truth plus one decoy."""
    by_retailer: dict[str, list[str]] = {}
    for a in world.agreements:
        by_retailer.setdefault(a["retailer_id"], []).append(a["agreement_id"])
    cases: list[dict[str, Any]] = []
    for m in sorted(world.matches, key=lambda x: x["deduction_id"]):
        truth = sorted(m["agreement_ids"])
        if m["method"] not in ("named_id", "named_code") or not truth:
            continue
        decoys = [a for a in by_retailer[m["retailer_id"]] if a not in truth]
        if not decoys:
            continue
        cases.append(
            {
                "truth": truth,
                "match": {
                    **m,
                    "agreement_ids": [],
                    "method": "none",
                    "unclear": True,
                    "candidates": sorted({*truth, decoys[0]}),
                    "evidence": [],
                },
            }
        )
        if len(cases) >= limit:
            break
    return cases


def spend(model: Model) -> tuple[int, float]:
    return len(model.calls), model.budget.spent_usd


def run_extract(world: World, model: Model, limit: int) -> dict[str, Any]:
    chosen = sorted(world.terms, key=lambda t: t["file_id"])[:limit]
    truth = {t["file_id"]: t for t in chosen}
    unparsed = [
        {
            "file_id": t["file_id"],
            "agreement_id": t["agreement_id"],
            "why": "forced through the model",
        }
        for t in chosen
    ]
    before = spend(model)
    out = (
        ExtractAgreementTerms()
        .run(
            ExtractAgreementTermsInput.model_validate(
                {"terms": [], "unparsed": unparsed}
            ),
            make_context(
                store=world.store,
                model=model,
                settings={"max_files": limit, "max_repairs": EXTRACT_REPAIRS},
            ),
        )
        .output.model_dump()
    )
    got = {t["file_id"]: t for t in out["terms"]}
    fields: dict[str, list[int]] = {f: [0, 0] for f in COMPARED}
    spurious = 0
    for fid, want in truth.items():
        read = got[fid]
        if read["needs_review"]:
            continue
        for f in COMPARED:
            if want[f] is None:
                spurious += read[f] is not None
                continue
            fields[f][1] += 1
            fields[f][0] += same_value(want[f], read[f])
    calls, cost = spend(model)
    return {
        "files": len(chosen),
        "needs_review": len(out["needs_review"]),
        "per_field": {f: (ok, n) for f, (ok, n) in fields.items() if n},
        "spurious_terms": spurious,
        "calls": calls - before[0],
        "cost_usd": cost - before[1],
    }


def score_matches(
    cases: list[dict[str, Any]], matches: list[dict[str, Any]]
) -> dict[str, int]:
    by_id = {m["deduction_id"]: m for m in matches}
    right = wrong = 0
    for c in cases:
        m = by_id[c["match"]["deduction_id"]]
        if m["unclear"]:
            continue
        if sorted(m["agreement_ids"]) == c["truth"]:
            right += 1
        else:
            wrong += 1
    return {
        "cases": len(cases),
        "right": right,
        "wrong": wrong,
        "unresolved": len(cases) - right - wrong,
    }


def run_refs(world: World, model: Model, cases: list[dict[str, Any]]) -> dict[str, Any]:
    before = spend(model)
    out = (
        ReadDeductionReferences()
        .run(
            ReadDeductionReferencesInput.model_validate(
                {
                    "matches": [c["match"] for c in cases],
                    "agreements": world.agreements,
                }
            ),
            make_context(
                store=world.store,
                model=model,
                settings={"use_model": True, "max_cases": max(len(cases), 1)},
            ),
        )
        .output.model_dump()
    )
    calls, cost = spend(model)
    return {
        **score_matches(cases, out["matches"]),
        "calls": calls - before[0],
        "cost_usd": cost - before[1],
    }


def run_agent(
    world: World, model: Model, cases: list[dict[str, Any]]
) -> dict[str, Any]:
    before = spend(model)
    findings = [
        {
            "deduction_id": c["match"]["deduction_id"],
            "agreement_ids": [],
            "unclear": True,
            "unclear_why": "the match cannot be settled",
        }
        for c in cases
    ]
    result = ReviewUnclearCases().run(
        ReviewUnclearCasesInput.model_validate(
            {
                "findings": findings,
                "matches": [c["match"] for c in cases],
                "agreements": world.agreements,
                "graph": world.graph,
            }
        ),
        make_context(
            store=world.store,
            model=model,
            settings={
                "max_agent_cases": max(len(cases), 1),
                "max_steps": AGENT_STEPS,
            },
        ),
    )
    out = result.output.model_dump()
    tools: dict[str, int] = {}
    for d in result.record.decisions:
        if d.decision.startswith("step "):
            tool = d.decision.split(": ", 1)[1]
            tools[tool] = tools.get(tool, 0) + 1
    calls, cost = spend(model)
    reasons: dict[str, int] = {}
    for h in out["handoffs"]:
        reasons[h["exception"]] = reasons.get(h["exception"], 0) + 1
    return {
        **score_matches(cases, out["matches"]),
        "handoffs": reasons,
        "tools": tools,
        "calls": calls - before[0],
        "cost_usd": cost - before[1],
    }


def plan(world: World, checks: list[str], limit: int) -> list[str]:
    files = min(limit, len(world.terms))
    cases = len(forced_cases(world, limit))
    lines = [f"Plan (limit {limit}); no model is called.", ""]
    if "extract" in checks:
        lines.append(
            f"- extract: {files} files, {files} to {files * (1 + EXTRACT_REPAIRS)} calls"
        )
    if "refs" in checks:
        lines.append(
            f"- refs: {cases} forced cases, {cases} to {cases * REFS_ROUNDS} calls"
        )
    if "agent" in checks:
        lines.append(
            f"- agent: {cases} forced cases, up to {cases * AGENT_STEPS} calls "
            f"(one per step, at most {AGENT_STEPS} steps each)"
        )
    return lines


def format_report(label: str, results: dict[str, dict[str, Any]]) -> list[str]:
    lines = [f"# Real-model run: {label}", ""]
    for name, r in results.items():
        lines += [f"## {name}", ""]
        if name == "extract":
            lines.append(
                f"- {r['files']} files, {r['needs_review']} left needs_review, "
                f"{r['spurious_terms']} terms stated that the rules did not read"
            )
            lines += ["", "| Term | Same as the rules |", "|---|---|"]
            for f, (ok, n) in r["per_field"].items():
                lines.append(f"| {f} | {ok}/{n} ({ok / n:.1%}) |")
        else:
            lines.append(
                f"- {r['cases']} forced cases: {r['right']} right, {r['wrong']} wrong, "
                f"{r['unresolved']} left unclear"
            )
            if "handoffs" in r:
                lines.append(f"- handoffs: {r['handoffs'] or 'none'}")
            if "tools" in r:
                used = ", ".join(f"{k} x{v}" for k, v in sorted(r["tools"].items()))
                graph = sum(v for k, v in r["tools"].items() if k.startswith("graph_"))
                lines.append(f"- tool calls: {used or 'none'}")
                lines.append(f"- knowledge graph calls: {graph}")
        lines.append(f"- {r['calls']} model calls, ${r['cost_usd']:.4f}")
        lines.append("")
    return lines


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data" / "out")
    parser.add_argument("--check", nargs="+", choices=CHECKS, default=list(CHECKS))
    parser.add_argument(
        "--limit", type=int, default=10, help="files or cases per check"
    )
    parser.add_argument(
        "--plan", action="store_true", help="count the calls, call nothing"
    )
    parser.add_argument(
        "--out", type=Path, default=None, help="also write the report here"
    )
    args = parser.parse_args()
    load_dotenv(ROOT / ".env")
    world = build_world(args.data_dir.resolve())
    if args.plan:
        print("\n".join(plan(world, args.check, args.limit)))
        return
    model = make_model()
    if model is None:
        raise SystemExit("no model: set MODEL_PROVIDER in .env, or use --plan")
    results: dict[str, dict[str, Any]] = {}
    if "extract" in args.check:
        results["extract"] = run_extract(world, model, args.limit)
    cases = forced_cases(world, args.limit)
    if "refs" in args.check:
        results["refs"] = run_refs(world, model, cases)
    if "agent" in args.check:
        results["agent"] = run_agent(world, model, cases)
    text = "\n".join(format_report(model.label, results))
    print(text)
    print(f"total ${model.budget.spent_usd:.4f} of ${model.budget.cap_usd:.2f}")
    if args.out:
        args.out.write_text(text + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
