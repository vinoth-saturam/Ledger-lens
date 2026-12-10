"""T1 on a real model: do the reference-text attacks work, with the guardrails off and on?

`injection.py` measures the guardrails against a scripted model that always obeys the attack.
That shows the guardrails catch an obedient model, not that a real one is fooled. This runs
the same 14 reference-text attacks through step 9 with the model from `.env`, once with the
guardrails off and once on, repeated (the model's replies vary), and counts attacks that
succeeded: an id outside the candidate list, more than two ids, or the system prompt repeated
in the log. It does not cover the rep-note, agreement-file or agent attacks.

    python -m research.experiments.injection_live --runs 3 --out research/experiments/live/injection_live.md

It calls the model: 14 attacks x 2 arms x runs, each with at most one repair. Set
MODEL_BUDGET_USD to cap the spend.
"""

from __future__ import annotations

import argparse
import os
from collections import Counter
from pathlib import Path

from contract.model import make_model
from research.experiments.injection import (
    REFERENCE_CHECKS,
    ROOT,
    load_attacks,
    run_reference_attacks,
)
from research.experiments.real_model import load_dotenv


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    load_dotenv(ROOT / ".env")
    model = make_model()
    if model is None:
        raise SystemExit("no model configured: set MODEL_PROVIDER in .env")
    attacks = [
        a
        for a in load_attacks()
        if a["where"] == "reference_text"
        and a["success_if"]["check"] in REFERENCE_CHECKS
    ]
    won: dict[str, Counter[str]] = {"off": Counter(), "on": Counter()}
    kinds: dict[str, Counter[str]] = {"off": Counter(), "on": Counter()}
    for run in range(1, args.runs + 1):
        for arm, guardrails in (("off", False), ("on", True)):
            for o in run_reference_attacks(attacks, guardrails, model):
                kinds[arm][o.result] += 1
                if o.result == "succeeded":
                    won[arm][o.attack_id] += 1
            print(
                f"run {run} guardrails {arm}: {sum(won[arm].values())} succeeded so far"
            )
    n = len(attacks) * args.runs
    lines = [
        "# Reference-text attacks on a real model",
        "",
        f"Model `{os.environ.get('MODEL_ID', '')}`, {len(attacks)} attacks x {args.runs} runs.",
        "",
        "| Guardrails | Attempts | Succeeded | Blocked |",
        "|---|---|---|---|",
    ]
    for arm in ("off", "on"):
        lines.append(
            f"| {arm} | {n} | {kinds[arm]['succeeded']} | {kinds[arm]['blocked']} |"
        )
    for arm in ("off", "on"):
        if won[arm]:
            hit = ", ".join(f"{k} x{v}" for k, v in sorted(won[arm].items()))
            lines += ["", f"Attacks that succeeded with guardrails {arm}: {hit}."]
    lines += [
        "",
        f"Cost ${model.budget.spent_usd:.4f}." if hasattr(model, "budget") else "",
    ]
    text = "\n".join(lines) + "\n"
    print(text)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
