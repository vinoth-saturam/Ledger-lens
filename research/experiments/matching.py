"""R2: which agreement does a deduction pay for? Exact keys, fuzzy scoring, a model, or all three.

Four methods on the same deductions, scored against the answer key and against the 100
hand-matched deductions (research/hand_labels.csv):

    A  exact keys   agreement ids and promo codes found in the text (formatting noise
                    removed); if none is named, fit by retailer, cited stores and dates.
                    This is the rules step of the chain (blocks/match_deductions).
    B  fuzzy        similarity of the text to the retailer's ids and codes, with thresholds;
                    no fit step, so a deduction that names nothing gets no agreement.
    C  model        the model reads the text and picks from all of the retailer's agreements
                    (blocks/read_deduction_references, with its guardrails and answer checks).
    D  hybrid       A when it names an id or code; else B when it finds a near match; else
                    the model when B is unsure or A is unclear; else A's fit (or its "none").

Two data sets, same deductions: `clean` (the generated text) and `noisy` (the same
deductions with the id or code mis-typed or dropped in about half of those that name one:
OCR-style swaps, a dropped character, a stray space, or the identifier removed). The noise
is synthetic and fixed by the deduction id; truth does not change. Clean is the data the
judges' generator makes; noisy is the hard set.

    python -m research.experiments.matching --data-dir data/out                  # A, B, D without a model
    python -m research.experiments.matching --data-dir data/out --live --runs 3  # all four, 3 model runs
    python -m research.experiments.matching --data-dir data/out --plan           # model calls, no model

For each method it reports: right / wrong / left unclear on all deductions, on those that have
an agreement, and on the hand-matched 100; cost and model calls; and how the wrong matches
flow into findings: the rules run on that method's matches and are scored against the key.
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

from blocks.apply_finding_rules.block import ApplyFindingRules, ApplyFindingRulesInput
from blocks.match_deductions.block import (
    REF_CODE_RE,
    REF_ID_RE,
    EffectiveTerms,
    MatchDeductionsSettings,
    match_one,
)
from blocks.read_deduction_references.block import (
    ReadDeductionReferences,
    ReadDeductionReferencesInput,
)
from contract.block import make_context
from contract.model import FakeModel, Model, make_model
from contract.store import Store
from research.eval import PLANTED, right_finding
from research.experiments.real_model import World, build_world, load_dotenv

ROOT = Path(__file__).resolve().parents[2]
HAND = ROOT / "research" / "hand_labels.csv"
DATASETS = ("clean", "noisy")
METHODS = ("A", "B", "C", "D")
NAMES = {"A": "exact keys", "B": "fuzzy", "C": "model", "D": "hybrid"}
PRICE_IN, PRICE_OUT = 5.0, 25.0  # the adapter's placeholder, USD per million tokens
HIT, MAYBE = 0.85, 0.70  # fuzzy: a hit at or above HIT; unclear from MAYBE up to HIT
MAX_NAMED = 2
OCR = {"0": "O", "1": "l", "5": "S", "8": "B"}
TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9\-]*")


@dataclass
class Pred:
    """What a method says about one deduction."""

    ids: list[str] = field(default_factory=list)
    unclear: bool = False
    how: str = ""


Row = dict[str, Any]


# --- the noisy data set -----------------------------------------------------------


def perturb(text: str, deduction_id: str) -> str:
    """The same reference text with its id or code mis-typed or dropped, fixed by the id."""
    rng = random.Random(f"{deduction_id}:noise")
    spans = [m.span() for m in REF_ID_RE.finditer(text)] + [
        m.span() for m in REF_CODE_RE.finditer(text)
    ]
    if not spans:
        return text
    roll = rng.random()
    start, end = rng.choice(spans)
    named = text[start:end]
    if roll < 0.15:
        return (text[:start] + text[end:]).replace("  ", " ").strip()
    if roll >= 0.55:
        return text
    kind = rng.choice(("ocr", "drop", "space"))
    digits = [i for i, c in enumerate(named) if c in OCR]
    if kind == "ocr" and digits:
        i = rng.choice(digits)
        broken = named[:i] + OCR[named[i]] + named[i + 1 :]
    elif kind == "space" and len(named) > 3:
        i = rng.randrange(2, len(named) - 1)
        broken = named[:i] + " " + named[i:]
    else:
        i = rng.randrange(1, len(named) - 1)
        broken = named[:i] + named[i + 1 :]
    return text[:start] + broken + text[end:]


# --- the methods ------------------------------------------------------------------


def by_retailer(world: World) -> dict[str, list[EffectiveTerms]]:
    out: dict[str, list[EffectiveTerms]] = {}
    for a in world.agreements:
        out.setdefault(a["retailer_id"], []).append(EffectiveTerms.model_validate(a))
    return out


def method_a(row: Row, mine: list[EffectiveTerms]) -> Pred:
    # Exact keys only: the pipeline's near-miss test (which sends a mistyped id to the
    # model) is what method D adds, so it is off here to keep A and D as defined.
    m = match_one(row, mine, set(), MatchDeductionsSettings(near_miss=False))
    return Pred(list(m.agreement_ids), m.unclear, m.method)


def norm(token: str) -> str:
    return token.upper().replace("-", "")


def windows(text: str) -> list[str]:
    tokens = [norm(t) for t in TOKEN.findall(text)]
    singles = [t for t in tokens if len(t) >= 4]
    pairs = [a + b for a, b in zip(tokens, tokens[1:], strict=False) if len(a + b) >= 4]
    return singles + pairs


def fuzzy_scores(text: str, mine: list[EffectiveTerms]) -> dict[str, float]:
    """Best similarity of any word (or two words joined) to each agreement's id or code."""
    ws = windows(text)
    scores: dict[str, float] = {}
    for a in mine:
        best = 0.0
        for target in (norm(a.agreement_id), norm(a.promo_code)):
            if not target:
                continue
            for w in ws:
                if abs(len(w) - len(target)) <= 2:
                    best = max(best, SequenceMatcher(None, w, target).ratio())
        scores[a.agreement_id] = best
    return scores


def method_b(row: Row, mine: list[EffectiveTerms]) -> Pred:
    scores = fuzzy_scores(str(row["reference_text"] or ""), mine)
    top = max(scores.values(), default=0.0)
    if top >= HIT:
        near = sorted(a for a, s in scores.items() if s >= top - 0.02 and s >= HIT)
        if len(near) > MAX_NAMED:
            return Pred([], True, "fuzzy-ambiguous")
        return Pred(near, False, "fuzzy")
    if top >= MAYBE:
        return Pred([], True, "fuzzy-unsure")
    return Pred([], False, "fuzzy-none")


def to_model(
    rows: list[Row],
    world: World,
    mine: dict[str, list[EffectiveTerms]],
    model: Model,
) -> dict[str, Pred]:
    """Step 9 on these rows: the model picks from all of the retailer's agreements."""
    store = Store()
    store.write("clean.deductions", rows)
    matches = [
        {
            "deduction_id": r["deduction_id"],
            "retailer_id": r["retailer_id"],
            "agreement_ids": [],
            "method": "none",
            "unclear": True,
            "candidates": sorted(
                a.agreement_id for a in mine.get(r["retailer_id"], [])
            ),
        }
        for r in rows
        if mine.get(r["retailer_id"])
    ]
    out = (
        ReadDeductionReferences()
        .run(
            ReadDeductionReferencesInput.model_validate(
                {"matches": matches, "agreements": world.agreements}
            ),
            make_context(
                store=store,
                model=model,
                settings={"use_model": True, "max_cases": max(len(rows), 1)},
            ),
        )
        .output
    )
    return {
        m.deduction_id: Pred(list(m.agreement_ids), m.unclear, "model")
        for m in out.matches
    }


def predict(
    method: str,
    rows: list[Row],
    world: World,
    model: Model | None,
) -> dict[str, Pred]:
    """One method on these rows. B, A and the first two steps of D are free."""
    mine = by_retailer(world)
    free = {
        r["deduction_id"]: (
            method_a(r, mine.get(r["retailer_id"], [])),
            method_b(r, mine.get(r["retailer_id"], [])),
        )
        for r in rows
    }
    if method == "A":
        return {i: a for i, (a, _) in free.items()}
    if method == "B":
        return {i: b for i, (_, b) in free.items()}
    pending: list[Row] = []
    preds: dict[str, Pred] = {}
    if method == "D":
        for r in rows:
            a, b = free[r["deduction_id"]]
            if a.ids and a.how in ("named_id", "named_code"):
                preds[r["deduction_id"]] = a
            elif b.ids:
                preds[r["deduction_id"]] = b
            elif b.unclear:
                preds[r["deduction_id"]] = Pred([], True, "to-model")
                pending.append(r)  # B is unsure: the text half-names something
            elif a.ids or not a.unclear:
                preds[r["deduction_id"]] = a  # a unique fit, or a confident "none"
            else:
                preds[r["deduction_id"]] = Pred([], True, "to-model")
                pending.append(r)
    else:
        pending = rows
    if method == "C" or pending:
        if model is None:
            return {
                **preds,
                **{r["deduction_id"]: Pred([], True, "no model") for r in pending},
            }
        preds.update(to_model(pending, world, mine, model))
    return preds


# --- scoring ----------------------------------------------------------------------


def load_key(data_dir: Path) -> dict[str, dict[str, Any]]:
    path = data_dir / "_key" / "answer_key.json"
    records = json.loads(path.read_text(encoding="utf-8"))["records"]["deductions"]
    return {r["deduction_id"]: r for r in records}


def load_hand(
    path: Path = HAND, key: dict[str, dict[str, Any]] | None = None
) -> dict[str, list[str]]:
    """The hand-matched deductions. Given the data's answer key, the set is returned only if it
    was labelled on this data: its generator column must equal the key on every labelled row.
    On other data (a fresh seed, the judges' data) the same deduction ids mean other deductions,
    so scoring against the hand labels there would be meaningless; the result is then empty."""
    out: dict[str, list[str]] = {}
    generator: dict[str, list[str]] = {}
    with path.open(encoding="utf-8", newline="") as handle:
        for r in csv.DictReader(handle):
            text = (r["human_agreement_ids"] or "").strip()
            if text:
                out[r["deduction_id"]] = (
                    [] if text.lower() == "none" else text.split("|")
                )
                gen = (r.get("generator_agreement_ids") or "").strip()
                generator[r["deduction_id"]] = [g for g in gen.split("|") if g]
    if key is not None and any(
        did not in key or sorted(key[did]["agreement_ids"]) != sorted(ids)
        for did, ids in generator.items()
    ):
        return {}
    return out


def tally(preds: dict[str, Pred], truth: dict[str, list[str]]) -> dict[str, int]:
    right = wrong = left = 0
    for did, want in truth.items():
        p = preds.get(did, Pred([], True))
        if p.unclear:
            left += 1
        elif sorted(p.ids) == sorted(want):
            right += 1
        else:
            wrong += 1
    return {"n": len(truth), "right": right, "wrong": wrong, "unclear": left}


def flow(
    world: World, preds: dict[str, Pred], key: dict[str, dict[str, Any]]
) -> dict[str, int]:
    """Run the finding rules on this method's matches; score the findings against the key.

    A duplicate is judged against every other deduction, so when only some deductions are
    scored (`--hand-only`) the others keep their exact-key match."""
    others = [
        r for r in deduction_rows(world, "clean") if r["deduction_id"] not in preds
    ]
    every = {**(predict("A", others, world, None) if others else {}), **preds}
    matches = [
        {
            "deduction_id": did,
            "retailer_id": str(key_row_retailer(world, did)),
            "agreement_ids": p.ids,
            "method": "none",
            "unclear": p.unclear,
        }
        for did, p in every.items()
    ]
    out = (
        ApplyFindingRules()
        .run(
            ApplyFindingRulesInput.model_validate(
                {"matches": matches, "agreements": world.agreements}
            ),
            make_context(store=world.store),
        )
        .output
    )
    got = {f.deduction_id: f.model_dump() for f in out.findings}
    planted = [k for k in key.values() if k["finding"] in PLANTED]
    valid = [k for k in key.values() if k["finding"] == "valid"]
    wrong = {
        did
        for did, p in preds.items()
        if not p.unclear and sorted(p.ids) != sorted(key[did]["agreement_ids"])
    }
    return {
        "planted": len(planted),
        "planted_right": sum(
            right_finding(k, got.get(k["deduction_id"])) for k in planted
        ),
        "valid": len(valid),
        "valid_disputed": sum(
            1
            for k in valid
            if got.get(k["deduction_id"], {}).get("finding") in PLANTED
            and not preds[k["deduction_id"]].unclear
        ),
        "valid_held": sum(
            1
            for k in valid
            if preds[k["deduction_id"]].unclear
            or got.get(k["deduction_id"], {}).get("finding") not in ("valid", *PLANTED)
        ),
        "wrong_matches": len(wrong),
        "wrong_but_finding_right": sum(
            right_finding(key[d], got.get(d)) for d in wrong
        ),
    }


_RETAILERS: dict[int, dict[str, str]] = {}


def key_row_retailer(world: World, did: str) -> str:
    cache = _RETAILERS.setdefault(id(world), {})
    if not cache:
        for r in world.store.query(
            "SELECT deduction_id, retailer_id FROM clean.deductions"
        ):
            cache[r["deduction_id"]] = r["retailer_id"]
    return cache[did]


# --- running and reporting ---------------------------------------------------------


@dataclass
class Result:
    dataset: str
    method: str
    run: int
    all_: dict[str, int]
    with_agreement: dict[str, int]
    hand: dict[str, int]
    flow: dict[str, int]
    calls: int = 0
    cost_usd: float = 0.0


def deduction_rows(
    world: World, dataset: str, only: set[str] | None = None
) -> list[Row]:
    rows = world.store.query("SELECT * FROM clean.deductions ORDER BY deduction_id")
    if only is not None:
        rows = [r for r in rows if r["deduction_id"] in only]
    if dataset == "noisy":
        for r in rows:
            r["reference_text"] = perturb(
                str(r["reference_text"] or ""), str(r["deduction_id"])
            )
    return rows


def run_method(
    world: World,
    key: dict[str, dict[str, Any]],
    hand: dict[str, list[str]],
    dataset: str,
    method: str,
    run: int,
    model: Model | None,
    only: set[str] | None = None,
) -> Result:
    rows = deduction_rows(world, dataset, only)
    if only is not None:
        key = {d: k for d, k in key.items() if d in only}
    before = len(model.calls) if model else 0
    preds = predict(method, rows, world, model)
    mine = model.calls[before:] if model else []
    truth = {d: list(k["agreement_ids"]) for d, k in key.items()}
    return Result(
        dataset,
        method,
        run,
        tally(preds, truth),
        tally(preds, {d: t for d, t in truth.items() if t}),
        tally(preds, {d: t for d, t in hand.items() if d in preds}),
        flow(world, preds, key),
        len(mine),
        sum(c.cost_usd for c in mine),
    )


def format_report(results: list[Result], runs: int = 1) -> list[str]:
    lines = [
        "| Data | Method | Right (all) | Right (with an agreement) | Right (hand-matched 100) | "
        "Left unclear | Model calls | Cost (USD) |",
        "|---|---|---|---|---|---|---|---|",
    ]

    def pct(d: dict[str, int]) -> str:
        return f"{d['right']}/{d['n']} ({d['right'] / d['n']:.1%})" if d["n"] else "-"

    for dataset in DATASETS:
        for method in METHODS:
            mine = [r for r in results if r.dataset == dataset and r.method == method]
            if not mine:
                continue
            first = mine[0]
            spread = ""
            if len(mine) > 1:
                rates = [
                    r.with_agreement["right"] / r.with_agreement["n"] for r in mine
                ]
                spread = f" (runs {min(rates):.1%} to {max(rates):.1%})"
            lines.append(
                f"| {dataset} | {method} {NAMES[method]} | {pct(first.all_)} | "
                f"{pct(first.with_agreement)}{spread} | {pct(first.hand)} | "
                f"{first.all_['unclear']} | {sum(r.calls for r in mine) // len(mine)} | "
                f"{sum(r.cost_usd for r in mine) / len(mine):.4f} |"
            )
    lines += [
        "",
        "How wrong matches flow into findings (the finding rules run on each method's matches):",
        "",
        "| Data | Method | Wrong matches | ...still a right finding | Planted with right finding | Valid found invalid or partial | Valid held for the analyst |",
        "|---|---|---|---|---|---|---|",
    ]
    for dataset in DATASETS:
        for method in METHODS:
            mine = [r for r in results if r.dataset == dataset and r.method == method]
            if not mine:
                continue
            f = mine[0].flow
            lines.append(
                f"| {dataset} | {method} {NAMES[method]} | {f['wrong_matches']} | "
                f"{f['wrong_but_finding_right']} | {f['planted_right']}/{f['planted']} | "
                f"{f['valid_disputed']}/{f['valid']} | {f['valid_held']}/{f['valid']} |"
            )
    ran_model = any(r.method in ("C", "D") and r.calls for r in results)
    lines.append("")
    if not ran_model:
        lines.append(
            "No model was used: C is not run here, and D's model step did not run, so D "
            "leaves its unresolved deductions unclear. Run with --live for the model."
        )
    else:
        lines.append(
            f"Model methods ran {runs} time(s); the range is over those runs. Replies vary "
            "a little between runs."
        )
    lines.append(
        "The noisy set is the same deductions with synthetic typing errors in the id or "
        "code; it is a stress test, not the judges' data."
    )
    return lines


def plan(world: World, runs: int, only: set[str] | None = None) -> list[str]:
    """Model calls and an estimated cost, from the real prompts and a model that does nothing.

    Tokens are estimated at four characters each; the price is the placeholder the model
    adapter uses until MODEL_PRICE_PER_MTOK is set, so the dollar figure is a rough guide."""
    empty = '{"agreement_ids": [], "quote": "", "reason": "plan"}'
    lines = [f"{len(DATASETS)} data sets, {runs} run(s) each for C and D."]
    total_calls = 0
    total_cost = 0.0
    for method in ("C", "D"):
        for dataset in DATASETS:
            probe = FakeModel(
                [empty] * 3000,
                model_id="plan",
                price_in_per_mtok=PRICE_IN,
                price_out_per_mtok=PRICE_OUT,
            )
            predict(method, deduction_rows(world, dataset, only), world, probe)
            cost = sum(c.cost_usd for c in probe.calls) * runs
            total_calls += len(probe.calls) * runs
            total_cost += cost
            lines.append(
                f"- {method} on {dataset}: {len(probe.calls)} calls per run, "
                f"about ${cost / runs:.2f} per run"
            )
    lines.append(
        f"Total for {runs} run(s): {total_calls} calls, about ${total_cost:.2f} "
        f"at ${PRICE_IN:.0f}/${PRICE_OUT:.0f} per million tokens (placeholder price)."
    )
    return lines


def run_all(
    world: World,
    key: dict[str, dict[str, Any]],
    hand: dict[str, list[str]],
    model: Model | None,
    runs: int = 1,
    methods: tuple[str, ...] = METHODS,
    only: set[str] | None = None,
) -> list[Result]:
    results = []
    for dataset in DATASETS:
        for method in methods:
            if method in ("C", "D") and model is None and method == "C":
                continue
            n = runs if method in ("C", "D") and model is not None else 1
            for i in range(1, n + 1):
                results.append(
                    run_method(world, key, hand, dataset, method, i, model, only)
                )
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data" / "out")
    parser.add_argument("--live", action="store_true", help="use the model in .env")
    parser.add_argument("--runs", type=int, default=1, help="model runs (live only)")
    parser.add_argument(
        "--plan", action="store_true", help="count model calls, call nothing"
    )
    parser.add_argument(
        "--hand-only",
        action="store_true",
        help="score every method on the 100 hand-matched deductions only",
    )
    args = parser.parse_args()
    data_dir = args.data_dir.resolve()
    world = build_world(data_dir)
    key = load_key(data_dir)
    hand = load_hand(key=key)
    if args.hand_only and not hand:
        raise SystemExit(
            "research/hand_labels.csv was labelled on other data than this"
        )
    only = set(hand) if args.hand_only else None
    if args.plan:
        print("\n".join(plan(world, args.runs, only)))
        return
    model: Model | None = None
    if args.live:
        load_dotenv(ROOT / ".env")
        model = make_model()
        if model is None:
            raise SystemExit("no model: set MODEL_PROVIDER in .env, or drop --live")
    results = run_all(world, key, hand, model, args.runs, only=only)
    print("\n".join(format_report(results, args.runs)))
    if model is not None:
        print(f"\ntotal ${model.budget.spent_usd:.4f} of ${model.budget.cap_usd:.2f}")


if __name__ == "__main__":
    main()
