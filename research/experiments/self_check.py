"""T5: the self-check before filing, measured with and without it.

The rules chain is run on the data (rules only, no model). Its findings are the truth for
this test, because on data that follows the schema they equal the answer key. Then faults are
put in, the kind a bug, a bad agent correction or a hand edit between the rules and the
filing step could cause, and the filing step (`route_by_limits`) runs twice on the same faulty
findings: once as it is, once after `self_check_findings`.

    fault           what is changed (a seeded sample of each)
    wrong_amount    a fileable finding's disputable amount is multiplied by 1.5
    wrong_reason    a fileable finding gets another reason (full-amount reasons swap among themselves)
    valid_filed     a valid finding is made invalid for the full deduction amount
    thin_filed      an insufficient_evidence finding is made invalid for the full amount

A fault is "filed wrongly" when the route is auto_filed and the finding, reason or amount no
longer equal the truth (to the cent). The clean arm runs the check on the unfaulted findings:
every correct finding it holds is a false hold, and costs automatic filings.

    python -m research.experiments.self_check --data-dir data/out
"""

from __future__ import annotations

import argparse
import random
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

from blocks.apply_finding_rules.block import ApplyFindingRules, ApplyFindingRulesInput
from blocks.route_by_limits.block import RouteByLimits, RouteByLimitsInput
from blocks.self_check_findings.block import (
    SelfCheckFindings,
    SelfCheckFindingsInput,
)
from contract.block import make_context
from research.experiments.real_model import World, build_world

FULL = ["duplicate", "outside_dates", "wrong_stores", "below_compliance"]
PER_FAULT = 20


@dataclass
class Arm:
    label: str
    faults: int
    filed_wrongly: int
    valid_filed: int


def truth_findings(world: World) -> list[dict[str, Any]]:
    out = ApplyFindingRules().run(
        ApplyFindingRulesInput.model_validate(
            {"matches": world.matches, "agreements": world.agreements}
        ),
        make_context(store=world.store),
    )
    return [f.model_dump() for f in out.output.findings]


def inject(
    truth: list[dict[str, Any]], seed: int = 7
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Faulty copies of the findings, and which deduction got which fault."""
    rng = random.Random(seed)
    faulty = {f["deduction_id"]: dict(f) for f in truth}
    fileable = sorted(
        f["deduction_id"] for f in truth if f["finding"] in ("invalid", "partial")
    )
    valid = sorted(f["deduction_id"] for f in truth if f["finding"] == "valid")
    thin = sorted(
        f["deduction_id"] for f in truth if f["finding"] == "insufficient_evidence"
    )
    kind: dict[str, str] = {}
    amounts = {f["deduction_id"]: f["disputable_amount"] for f in truth}
    pool = rng.sample(fileable, min(2 * PER_FAULT, len(fileable)))
    for did in pool[:PER_FAULT]:
        faulty[did]["disputable_amount"] = round(amounts[did] * 1.5, 2)
        kind[did] = "wrong_amount"
    for did in pool[PER_FAULT:]:
        f = faulty[did]
        if f["reason"] in FULL:
            f["reason"] = FULL[(FULL.index(f["reason"]) + 1) % len(FULL)]
        else:
            f["finding"], f["reason"] = "invalid", "wrong_stores"
        kind[did] = "wrong_reason"
    return list(faulty.values()), kind | {
        d: "valid_filed" for d in rng.sample(valid, PER_FAULT)
    } | {d: "thin_filed" for d in rng.sample(thin, min(PER_FAULT, len(thin)))}


def amount_of(world: World, did: str) -> float:
    rows = world.store.query("SELECT deduction_id, amount FROM clean.deductions")
    return float({str(r["deduction_id"]): r["amount"] for r in rows}[did])


def run_arm(
    world: World, findings: list[dict[str, Any]], *, check: bool
) -> list[dict[str, Any]]:
    if check:
        out = SelfCheckFindings().run(
            SelfCheckFindingsInput.model_validate(
                {"findings": findings, "agreements": world.agreements}
            ),
            make_context(store=world.store),
        )
        findings = [f.model_dump() for f in out.output.findings]
    routed = RouteByLimits().run(
        RouteByLimitsInput.model_validate({"findings": findings}),
        make_context(store=world.store),
    )
    return [r.model_dump() for r in routed.output.records]


def same(a: dict[str, Any], b: dict[str, Any]) -> bool:
    return (
        a["finding"] == b["finding"]
        and a["reason"] == b["reason"]
        and Decimal(str(round(a["disputable_amount"], 2)))
        == Decimal(str(round(b["disputable_amount"], 2)))
    )


def filed(rows: list[dict[str, Any]]) -> set[str]:
    return {r["deduction_id"] for r in rows if r["route"] == "auto_filed"}


def measure(world: World) -> dict[str, Any]:
    truth = truth_findings(world)
    by_id = {f["deduction_id"]: f for f in truth}
    faulty, kind = inject(truth)
    for f in faulty:
        k = kind.get(f["deduction_id"])
        if k in ("valid_filed", "thin_filed"):
            f["finding"], f["reason"] = "invalid", "below_compliance"
            f["disputable_amount"] = amount_of(world, f["deduction_id"])
            f["evidence"] = by_id[f["deduction_id"]]["evidence"]
            f["exception"] = None
    arms: dict[str, list[Arm]] = {}
    for label, check in (("without", False), ("with", True)):
        routed = {r["deduction_id"]: r for r in run_arm(world, faulty, check=check)}
        rows: list[Arm] = []
        for name in ("wrong_amount", "wrong_reason", "valid_filed", "thin_filed"):
            ids = [d for d, k in kind.items() if k == name]
            wrong = [
                d
                for d in ids
                if routed[d]["route"] == "auto_filed" and not same(routed[d], by_id[d])
            ]
            rows.append(
                Arm(
                    name,
                    len(ids),
                    len(wrong),
                    sum(
                        by_id[d]["finding"] == "valid"
                        and routed[d]["route"] == "auto_filed"
                        for d in wrong
                    ),
                )
            )
        arms[label] = rows
    clean_without = run_arm(world, truth, check=False)
    clean_with = run_arm(world, truth, check=True)
    return {
        "arms": arms,
        "clean_filed": len(filed(clean_without)),
        "clean_filed_with": len(filed(clean_with)),
        "false_holds": sorted(filed(clean_without) - filed(clean_with)),
    }


def format_report(m: dict[str, Any]) -> list[str]:
    lines = [
        "# T5: self-check before filing, with and without",
        "",
        "Faults are put into the rules' findings (a seeded sample of each kind), then the "
        "filing step runs on them. A fault is filed wrongly when it is auto_filed and its "
        "finding, reason or amount differs from the rules' own result.",
        "",
        "| Fault | Injected | Filed wrongly without | Filed wrongly with |",
        "|---|---|---|---|",
    ]
    for off, on in zip(m["arms"]["without"], m["arms"]["with"], strict=True):
        lines.append(
            f"| {off.label} | {off.faults} | {off.filed_wrongly} | {on.filed_wrongly} |"
        )

    def total(arm: str) -> int:
        return sum(a.filed_wrongly for a in m["arms"][arm])

    count = sum(a.faults for a in m["arms"]["without"])
    valid_off = sum(a.valid_filed for a in m["arms"]["without"])
    lines += [
        f"| **all** | {count} | {total('without')} | {total('with')} |",
        "",
        f"Valid deductions filed automatically: {valid_off} without the check, "
        f"{sum(a.valid_filed for a in m['arms']['with'])} with it.",
        "",
        f"The price, on the unfaulted findings: {m['clean_filed']} automatic filings without the "
        f"check, {m['clean_filed_with']} with it, so {len(m['false_holds'])} correct filing(s) held "
        "for a person"
        + (f" ({', '.join(m['false_holds'][:5])})." if m["false_holds"] else "."),
    ]
    return lines


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", type=Path, default=Path("data/out"))
    args = parser.parse_args()
    print("\n".join(format_report(measure(build_world(args.data_dir)))))


if __name__ == "__main__":
    main()
