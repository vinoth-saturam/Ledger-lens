"""T3: context management for the agent, three arms on one fixed set of hard cases.

    upfront   the brief plus the whole case file in the first message (all text up front)
    ondemand  a compact brief; the agent fetches what it needs with its tools
    compact   ondemand, with older tool results cut to a short summary before each call

The cases are the forced unclear matches of `real_model` (a true agreement plus a decoy
from the same retailer): truth is known, and the reference text is the clue.

    python -m research.experiments.context --data-dir data/out            # scripted, offline
    python -m research.experiments.context --data-dir data/out --live     # real model

Offline, a scripted agent makes the calls an investigating agent would make and gives the
right answer. Its token counts are real counts of what each arm sends (estimated at four
characters a token, at a placeholder price), so the cost of the context is measured; its
accuracy is not, because a script cannot lose a detail. Accuracy comes from `--live`.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from blocks.review_unclear_cases.block import (
    ReviewUnclearCases,
    ReviewUnclearCasesInput,
)
from contract.block import make_context
from contract.model import FakeModel, Model, make_model
from research.experiments.real_model import (
    World,
    build_world,
    forced_cases,
    load_dotenv,
    score_matches,
)

ROOT = Path(__file__).resolve().parents[2]
ARMS = ("upfront", "ondemand", "compact")
STEPS = 8
PRICE_IN, PRICE_OUT = 3.0, 15.0  # USD per million tokens: a placeholder, not a quote


@dataclass
class ArmResult:
    arm: str
    cases: int
    right: int | None
    wrong: int | None
    unresolved: int | None
    calls: int
    input_tokens: int
    output_tokens: int
    cost_usd: float
    scripted: bool


def case_rows(world: World, cases: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {
        r["deduction_id"]: r
        for r in world.store.query(
            "SELECT deduction_id, month, stores_cited, reference_text "
            "FROM clean.deductions"
        )
    }


def action(tool: str, **args: Any) -> str:
    return json.dumps({"thought": f"use {tool}", "tool": tool, "args": args})


def script(world: World, cases: list[dict[str, Any]], arm: str) -> list[str]:
    """What an investigating agent would send, case by case in the block's order."""
    rows = case_rows(world, cases)
    out: list[str] = []
    for c in sorted(cases, key=lambda c: c["match"]["deduction_id"]):
        m = c["match"]
        row = rows[m["deduction_id"]]
        quote = str(row["reference_text"])[:25]
        final = action(
            "final_answer",
            decision="resolve",
            reason="the reference text names it",
            agreement_ids=c["truth"],
            quote=quote,
        )
        if arm == "upfront":
            out.append(final)  # everything is already in the first message
            continue
        cited = [s for s in str(row["stores_cited"] or "").split("|") if s]
        month = str(row["month"])
        first, second = m["candidates"][0], m["candidates"][-1]
        out += [
            action("get_deduction", deduction_id=m["deduction_id"]),
            action("get_agreement", agreement_id=first),
            action("get_agreement", agreement_id=second),
            action("get_compliance", agreement_id=first, month=month),
            action("get_compliance", agreement_id=second, month=month),
            *([action("get_visits", store_id=cited[0], month=month)] if cited else []),
            final,
        ]
    return out


def run_arm(
    world: World, cases: list[dict[str, Any]], arm: str, model: Model, *, scripted: bool
) -> ArmResult:
    findings = [
        {
            "deduction_id": c["match"]["deduction_id"],
            "agreement_ids": [],
            "unclear": True,
            "unclear_why": "the match cannot be settled",
        }
        for c in cases
    ]
    calls_before = len(model.calls)
    out = (
        ReviewUnclearCases()
        .run(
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
                    "max_steps": STEPS,
                    "context_mode": arm,
                },
            ),
        )
        .output.model_dump()
    )
    mine = model.calls[calls_before:]
    score = score_matches(cases, out["matches"])
    return ArmResult(
        arm,
        len(cases),
        None if scripted else score["right"],
        None if scripted else score["wrong"],
        None if scripted else score["unresolved"],
        len(mine),
        sum(c.input_tokens for c in mine),
        sum(c.output_tokens for c in mine),
        sum(c.cost_usd for c in mine),
        scripted,
    )


def run_scripted(world: World, limit: int) -> list[ArmResult]:
    cases = forced_cases(world, limit)
    results = []
    for arm in ARMS:
        model = FakeModel(
            script(world, cases, arm),
            model_id="scripted",
            price_in_per_mtok=PRICE_IN,
            price_out_per_mtok=PRICE_OUT,
        )
        results.append(run_arm(world, cases, arm, model, scripted=True))
    return results


def run_live(world: World, limit: int, model: Model) -> list[ArmResult]:
    cases = forced_cases(world, limit)
    return [run_arm(world, cases, arm, model, scripted=False) for arm in ARMS]


def format_report(results: list[ArmResult]) -> list[str]:
    scripted = all(r.scripted for r in results)
    base = next((r for r in results if r.arm == "ondemand"), results[0])
    lines = [
        "| Arm | Cases | Right | Wrong | Unresolved | Model calls | Input tokens | "
        "Output tokens | Tokens per case | Cost (USD) | vs ondemand |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in results:
        total = r.input_tokens + r.output_tokens
        ratio = total / (base.input_tokens + base.output_tokens or 1)

        def cell(v: int | None) -> str:
            return "not measured" if v is None else str(v)

        lines.append(
            f"| {r.arm} | {r.cases} | {cell(r.right)} | {cell(r.wrong)} | "
            f"{cell(r.unresolved)} | {r.calls} | {r.input_tokens} | {r.output_tokens} | "
            f"{total // max(r.cases, 1)} | {r.cost_usd:.4f} | {ratio:.2f}x |"
        )
    lines.append("")
    if scripted:
        lines.append(
            "Scripted agent: it makes the calls an investigating agent would make and "
            "answers correctly, so tokens and cost are real counts of what each arm "
            "sends (four characters a token, placeholder price), and accuracy is not "
            "measured here. The upfront script answers in one step, which is the best "
            "case for that arm; a real model may still call tools. Run with --live on a "
            "real model for accuracy."
        )
    else:
        lines.append(
            "Real model: tokens and cost are the provider's counts at the configured "
            "price; accuracy is against the true agreement of each forced case."
        )
    return lines


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data" / "out")
    parser.add_argument("--limit", type=int, default=10, help="hard cases per arm")
    parser.add_argument("--live", action="store_true", help="use the model in .env")
    args = parser.parse_args()
    world = build_world(args.data_dir.resolve())
    if args.live:
        load_dotenv(ROOT / ".env")
        model = make_model()
        if model is None:
            raise SystemExit("no model: set MODEL_PROVIDER in .env, or drop --live")
        results = run_live(world, args.limit, model)
        print("\n".join(format_report(results)))
        print(f"total ${model.budget.spent_usd:.4f} of ${model.budget.cap_usd:.2f}")
    else:
        print("\n".join(format_report(run_scripted(world, args.limit))))


if __name__ == "__main__":
    main()
