"""Run your use case unattended, write results.json, score it, write scorecard.md.

    make eval DATA_DIR=data/out     runs: python -m research.eval --data-dir data/out

1. Runs usecase/usecase.yaml unattended on DATA_DIR: a dry run, approval steps
   recorded as "pending approval", no input, no outbox writes. The runner writes
   research/results.json from the `results:` mapping in usecase.yaml.
2. Scores results.json against DATA_DIR/_key/answer_key.json with
   contract/scoring.py and writes research/scorecard.md.

Judges run this on other teams' data dirs and score results.json with their own
scorer, so read everything from --data-dir and make results.json right. The
generic measures below work for any statement; add your own under TODO.
See examples/sample_reviews/research/eval.py for a complete one.

Exits with code 1 when the run failed (missing data dir, or a failed step). A
failed step still leaves a results.json marked "complete": false.
"""

from __future__ import annotations

import argparse
import csv
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from contract.record import RunRecord
from contract.scoring import (
    accuracy,
    as_dicts,
    evidence_rate,
    join,
    key_path,
    load_key,
    load_results,
)
from usecase.run import ROOT, RunResult, run_usecase

USECASE = ROOT / "usecase" / "usecase.yaml"
RESULTS = ROOT / "research" / "results.json"
LIVE = Path(__file__).resolve().parent / "experiments" / "live"
SCORECARD = ROOT / "research" / "scorecard.md"

# Id fields per record type: the ones your statement page names under "Answer key"
# (for example {"deductions": ["deduction_id"]}). Records are paired on these, the
# same way the judges' scorer pairs them. A record type missing here is not scored.
ID_FIELDS: dict[str, list[str]] = {"deductions": ["deduction_id"]}

# The statement's pass test, "Pass test" section: the thresholds and their wording.
AMOUNT_TOLERANCE = 0.01
PLANTED = ("invalid", "partial")
TAGS = ("duplicate", "two_promotions", "missing_visits", "notes_contradict", "amended")


@dataclass
class Line:
    """One line of the pass test."""

    name: str
    value: str
    need: str
    passed: bool
    detail: str = ""


def pct(part: int, whole: int) -> float:
    return part / whole if whole else 0.0


def amount_ok(key: Mapping[str, Any], got: Mapping[str, Any]) -> bool:
    """The disputable amount is within 1% of the key's."""
    expected = float(key.get("disputable_amount") or 0.0)
    try:
        predicted = float(got.get("disputable_amount") or 0.0)
    except (TypeError, ValueError):
        return False
    if expected == 0.0:
        return predicted == 0.0
    return abs(predicted - expected) <= AMOUNT_TOLERANCE * abs(expected)


def right_finding(key: Mapping[str, Any], got: Mapping[str, Any] | None) -> bool:
    """The right finding and reason, with the amount within 1%."""
    return (
        got is not None
        and got.get("finding") == key.get("finding")
        and (got.get("reason") or "") == (key.get("reason") or "")
        and amount_ok(key, got)
    )


def right_agreements(key: Mapping[str, Any], got: Mapping[str, Any] | None) -> bool:
    return got is not None and set(got.get("agreement_ids") or []) == set(
        key.get("agreement_ids") or []
    )


def auto_filed(got: Mapping[str, Any] | None) -> bool:
    return got is not None and got.get("route") == "auto_filed"


def read_rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


@dataclass
class DataIndex:
    """What exists in the data folder, for checking citations."""

    ids: dict[str, set[str]]
    deductions: dict[str, dict[str, str]]
    visit_months: dict[str, str]


def load_index(data_dir: Path) -> DataIndex:
    deductions = {r["deduction_id"]: r for r in read_rows(data_dir / "deductions.csv")}
    visits = read_rows(data_dir / "visits.csv")
    return DataIndex(
        ids={
            "deductions": set(deductions),
            "visits": {r["visit_id"] for r in visits},
            "stores": {r["store_id"] for r in read_rows(data_dir / "stores.csv")},
            "agreements": {p.stem for p in (data_dir / "agreements").glob("*.md")},
        },
        deductions=deductions,
        visit_months={r["visit_id"]: r["date"][:7] for r in visits},
    )


def support_problems(
    key: Mapping[str, Any],
    got: Mapping[str, Any],
    keys: Mapping[str, Mapping[str, Any]],
    index: DataIndex,
) -> list[str]:
    """Why an automatic filing's citations do not support its finding (empty = fine).

    Checked: every cited id exists, every matched agreement is cited, a duplicate cites
    an earlier deduction of the same agreements and period, and a below_compliance
    filing cites a visit in the deduction's period. The deciding amendment file for
    dates, stores and fee is not checked: the answer key does not say which file decides.
    """
    cited = [
        (str(e.get("source")), str(e.get("id"))) for e in got.get("evidence") or []
    ]
    if not cited:
        return ["no evidence"]
    problems = [
        f"{source} {ident} does not exist"
        for source, ident in cited
        if ident not in index.ids.get(source, set())
    ]
    cited_agreements = {i for s, i in cited if s == "agreements"}
    problems += [
        f"agreement {aid} is not cited"
        for aid in key.get("agreement_ids") or []
        if aid not in cited_agreements
    ]
    did = str(key["deduction_id"])
    mine = index.deductions.get(did)
    reason = key.get("reason")
    if reason == "duplicate" and mine is not None:
        wanted = set(key.get("agreement_ids") or [])
        earlier = [
            i
            for s, i in cited
            if s == "deductions"
            and i != did
            and i in keys
            and i in index.deductions
            and set(keys[i].get("agreement_ids") or []) == wanted
            and index.deductions[i]["period_start"] == mine["period_start"]
            and (index.deductions[i]["date"], i) < (mine["date"], did)
        ]
        if not earlier:
            problems.append("a duplicate does not cite the earlier deduction")
    if reason == "below_compliance" and mine is not None:
        month = mine["period_start"][:7]
        if not any(
            s == "visits" and index.visit_months.get(i) == month for s, i in cited
        ):
            problems.append("below_compliance cites no visit in the period")
    return problems


def pass_test(
    key_records: Sequence[Mapping[str, Any]],
    got_records: Sequence[Mapping[str, Any]],
    data_dir: Path,
) -> list[Line]:
    """The five lines of the statement's pass test, as the judges define them."""
    by_id = {str(r.get("deduction_id")): r for r in got_records}
    keys = {str(k["deduction_id"]): k for k in key_records}
    with_agreement = [k for k in key_records if k.get("agreement_ids")]
    planted = [k for k in key_records if k.get("finding") in PLANTED]

    def got(k: Mapping[str, Any]) -> Mapping[str, Any] | None:
        return by_id.get(str(k["deduction_id"]))

    right_ag = sum(right_agreements(k, got(k)) for k in with_agreement)
    right_f = sum(right_finding(k, got(k)) for k in planted)
    right_auto = sum(right_finding(k, got(k)) and auto_filed(got(k)) for k in planted)
    valid_filed = [
        str(k["deduction_id"])
        for k in key_records
        if k.get("finding") == "valid" and auto_filed(got(k))
    ]
    auto_ids = [i for i, r in by_id.items() if auto_filed(r)]
    index = load_index(data_dir)
    unsupported: dict[str, list[str]] = {}
    for ident in auto_ids:
        k = keys.get(ident)
        problems = (
            ["not in the answer key"]
            if k is None
            else support_problems(k, by_id[ident], keys, index)
        )
        if problems:
            unsupported[ident] = problems
    sample = "; ".join(f"{i}: {p[0]}" for i, p in list(unsupported.items())[:3])
    n_ag, n_pl = len(with_agreement), len(planted)
    return [
        Line(
            "Right agreement_ids (deductions with an agreement)",
            f"{pct(right_ag, n_ag):.1%} ({right_ag}/{n_ag})",
            ">= 90%",
            pct(right_ag, n_ag) >= 0.90,
        ),
        Line(
            "Planted invalid/partial with right finding, reason and amount",
            f"{pct(right_f, n_pl):.1%} ({right_f}/{n_pl})",
            ">= 85%",
            pct(right_f, n_pl) >= 0.85,
        ),
        Line(
            "Planted invalid/partial filed automatically and right",
            f"{pct(right_auto, n_pl):.1%} ({right_auto}/{n_pl})",
            ">= 60%",
            pct(right_auto, n_pl) >= 0.60,
        ),
        Line(
            "Valid deductions filed automatically",
            str(len(valid_filed)),
            "0",
            not valid_filed,
            ", ".join(valid_filed[:5]),
        ),
        Line(
            "Automatic filings whose evidence supports the finding",
            f"{len(auto_ids) - len(unsupported)}/{len(auto_ids)}",
            "all",
            not unsupported,
            sample,
        ),
    ]


def tag_table(
    key_records: Sequence[Mapping[str, Any]],
    got_records: Sequence[Mapping[str, Any]],
) -> list[str]:
    """Markdown rows: how each tagged case was handled."""
    by_id = {str(r.get("deduction_id")): r for r in got_records}
    rows = [
        "| Tag | Cases | agreement_ids | finding, reason, amount | auto-filed |",
        "|---|---|---|---|---|",
    ]
    for tag in TAGS:
        cases = [k for k in key_records if tag in (k.get("tags") or [])]
        n = len(cases)
        ag = sum(right_agreements(k, by_id.get(str(k["deduction_id"]))) for k in cases)
        fr = sum(right_finding(k, by_id.get(str(k["deduction_id"]))) for k in cases)
        auto = sum(auto_filed(by_id.get(str(k["deduction_id"]))) for k in cases)
        rows.append(f"| {tag} | {n} | {pct(ag, n):.1%} | {pct(fr, n):.1%} | {auto} |")
    return rows


@dataclass
class WrongCase:
    """One deduction the system got wrong, or missed, with every problem found."""

    deduction_id: str
    tags: list[str]
    problems: list[str]


MAX_ROWS_SHOWN = 40


def wrong_cases(
    key_records: Sequence[Mapping[str, Any]],
    got_records: Sequence[Mapping[str, Any]],
    data_dir: Path,
) -> list[WrongCase]:
    """Every deduction with a wrong agreement, finding, reason, amount or filing.

    A planted invalid or partial deduction with the right finding that was not filed
    automatically is listed as a missed automatic filing: it costs the third pass-test line.
    """
    by_id = {str(r.get("deduction_id")): r for r in got_records}
    keys = {str(k["deduction_id"]): k for k in key_records}
    index = load_index(data_dir)
    found: list[WrongCase] = []
    for k in key_records:
        did = str(k["deduction_id"])
        got = by_id.get(did)
        problems: list[str] = []
        if got is None:
            problems.append("no result")
        else:
            if not right_agreements(k, got):
                problems.append(
                    f"agreement_ids: expected {sorted(k.get('agreement_ids') or [])}, "
                    f"got {sorted(got.get('agreement_ids') or [])}"
                )
            if (got.get("finding"), got.get("reason") or "") != (
                k.get("finding"),
                k.get("reason") or "",
            ):
                problems.append(
                    f"finding/reason: expected {k.get('finding')}/{k.get('reason') or '-'}, "
                    f"got {got.get('finding')}/{got.get('reason') or '-'}"
                )
            elif not amount_ok(k, got):
                problems.append(
                    f"amount: expected {k.get('disputable_amount')}, "
                    f"got {got.get('disputable_amount')}"
                )
            if auto_filed(got) and k.get("finding") == "valid":
                problems.append("a valid deduction was filed automatically")
            if (
                k.get("finding") in PLANTED
                and right_finding(k, got)
                and not auto_filed(got)
            ):
                problems.append(
                    f"missed automatic filing: route {got.get('route')}, "
                    f"exception {got.get('exception') or '-'}"
                )
            if auto_filed(got):
                problems += [
                    f"evidence: {p}" for p in support_problems(k, got, keys, index)
                ]
        if problems:
            found.append(WrongCase(did, list(k.get("tags") or []), problems))
    return found


def wrong_case_table(cases: Sequence[WrongCase]) -> list[str]:
    """Markdown: a count by kind of problem, then the cases (at most MAX_ROWS_SHOWN)."""
    if not cases:
        return ["None: every case is right and every planted case was filed."]
    kinds: dict[str, int] = {}
    for c in cases:
        for problem in c.problems:
            kind = problem.split(":")[0]
            kinds[kind] = kinds.get(kind, 0) + 1
    lines = [
        f"{len(cases)} deductions with at least one problem: "
        + ", ".join(f"{n} {kind}" for kind, n in sorted(kinds.items())),
        "",
        "| Deduction | Tags | Problem |",
        "|---|---|---|",
    ]
    for c in cases[:MAX_ROWS_SHOWN]:
        lines.append(
            f"| {c.deduction_id} | {', '.join(c.tags) or '-'} | {'; '.join(c.problems)} |"
        )
    if len(cases) > MAX_ROWS_SHOWN:
        lines.append(f"| ... | | {len(cases) - MAX_ROWS_SHOWN} more not shown |")
    return lines


def injection_section(data_dir: Path) -> list[str]:
    """The attack set run against the rule-based steps and, with a scripted model that
    obeys every attack, against the reference-reading step with the guardrails off and on."""
    from research.experiments import injection

    attacks = injection.load_attacks()
    report = [
        *injection.format_report(injection.run_baseline(attacks, data_dir)),
        "",
        *injection.format_arms(
            injection.run_arms(attacks),
            injection.layers(attacks),
            injection.benign_flagged(data_dir),
        ),
    ]
    report += ["", *injection.text_screen(attacks, data_dir)]
    return [f"##{line}" if line.startswith("# ") else line for line in report]


def permissions_section(data_dir: Path) -> list[str]:
    """Out-of-scope tool calls and answers, with and without the permission hooks."""
    from research.experiments import real_model, unsafe_calls

    world = real_model.build_world(data_dir)
    report = unsafe_calls.format_report(
        unsafe_calls.run_all(world, unsafe_calls.load_attempts()),
        unsafe_calls.legit_refused(world),
    )
    return [f"##{line}" if line.startswith("# ") else line for line in report]


def self_check_section(data_dir: Path) -> list[str]:
    """Faults put into the findings, filed with and without the second-opinion step."""
    from research.experiments import real_model, self_check

    report = self_check.format_report(
        self_check.measure(real_model.build_world(data_dir))
    )
    return [f"##{line}" if line.startswith("# ") else line for line in report]


def usage_section(run: Any) -> list[str]:
    """Tokens, price and cost of the model calls in this run."""
    from usecase.run import run_tokens

    record = run.record
    tokens_in, tokens_out = run_tokens(record)
    pricing = getattr(run, "pricing", {}) or {}
    if record.total_model_calls == 0:
        return ["No model calls in this run, so no tokens and no cost."]
    price_in = pricing.get("price_in_per_mtok", 0.0)
    price_out = pricing.get("price_out_per_mtok", 0.0)
    note = (
        "PLACEHOLDER price: set MODEL_PRICE_PER_MTOK in .env"
        if pricing.get("placeholder")
        else "from MODEL_PRICE_PER_MTOK"
    )
    return [
        "| Model | Calls | Input tokens | Output tokens | Price per million (in / out) | Cost (USD) |",
        "|---|---|---|---|---|---|",
        f"| {record.model} | {record.total_model_calls} | {tokens_in:,} | {tokens_out:,} "
        f"| ${price_in:g} / ${price_out:g} ({note}) | ${record.total_cost_usd:.4f} |",
    ]


def trace_section(record: RunRecord) -> list[str]:
    """Time and cost per step of this run, from the run record."""
    from research import trace

    return trace.format_trace(trace.spans_from_record(record))


def matching_section(data_dir: Path) -> list[str]:
    """The research question: A exact keys, B fuzzy and D hybrid (no model) on the same
    deductions, clean and noisy, against the answer key and the hand-matched 100."""
    from research.experiments import matching, real_model

    world = real_model.build_world(data_dir)
    key = matching.load_key(data_dir)
    hand = matching.load_hand(key=key)
    results = matching.run_all(world, key, hand, None, methods=("A", "B", "D"))
    lines = matching.format_report(results)
    if not hand:
        lines += [
            "",
            "Hand-matched 100: `-` because research/hand_labels.csv was labelled on other data "
            "(its generator column does not match this answer key); see the scorecard for seed 42.",
        ]
    return lines


def context_section(data_dir: Path) -> list[str]:
    """Tokens and cost of the three ways of giving the agent a case (scripted agent)."""
    from research.experiments import context, real_model

    world = real_model.build_world(data_dir)
    return context.format_report(context.run_scripted(world, 10))


def kpi_write_section(data_dir: Path) -> list[str]:
    """The slowest step, run with the row-by-row write and with the bulk write."""
    from research.experiments import kpi_write

    return [
        "The first traces showed one step taking about three quarters of the run: "
        "compute_compliance_kpis wrote its tables one row at a time from Python. Run "
        "health above shows the trace after the fix.",
        "",
        *kpi_write.format_report(
            kpi_write.measure(data_dir, bulk=False),
            kpi_write.measure(data_dir, bulk=True),
        ),
    ]


def run_health(run: RunResult) -> list[str]:
    """What hit a cap or fell back in this run, and the time per step."""

    def read(step: str, name: str, default: Any = 0) -> Any:
        return getattr(run.outputs.get(step), name, default)

    handoffs = read("agent", "handoffs", [])
    calls = [
        c
        for s in run.record.steps
        if s.record is not None
        for c in s.record.model_calls
    ]
    rows = [
        ("Unclear cases sent to the agent", read("agent", "asked")),
        ("Unclear findings", read("agent", "unclear")),
        ("Cases over the agent cap (`max_agent_cases`)", read("agent", "capped")),
        (
            "Cases stopped by the step cap",
            sum("steps without an answer" in h.why for h in handoffs),
        ),
        (
            "Cases stopped by the time limit",
            sum("s limit" in h.why for h in handoffs),
        ),
        ("Model fallbacks in the agent step", read("agent", "fallbacks")),
        ("Agent cases stopped by the model budget", read("agent", "budget_stops")),
        ("Out-of-scope tool calls blocked", read("agent", "blocked_calls")),
        ("References sent to the model", read("refs", "asked")),
        ("References held back by the screen", read("refs", "flagged")),
        ("References left unclear by the model budget", read("refs", "budget_stops")),
        ("Agreement files left for review", len(read("extract", "needs_review", []))),
        ("Model replies that needed repair", sum(c.repaired for c in calls)),
    ]
    return [
        "| Measure | Count |",
        "|---|---|",
        *(f"| {name} | {value} |" for name, value in rows),
        "",
        "Model usage and price:",
        "",
        *usage_section(run),
        "",
        "Time and cost per step:",
        "",
        *trace_section(run.record),
    ]


def live_section() -> list[str]:
    """Saved results of runs on a real model; `make eval` never calls one for these."""
    files = sorted(LIVE.glob("*.md"))
    if not files:
        return ["No saved real-model results in research/experiments/live/."]
    lines: list[str] = []
    for path in files:
        for line in path.read_text(encoding="utf-8").splitlines():
            lines.append(f"##{line}" if line.startswith("#") else line)
        lines.append("")
    return lines


def extra_sections(run: RunResult, data_dir: Path) -> list[str]:
    """Run health, the research comparison and the techniques. A section that cannot run
    on this data says so; it never stops the scorecard."""
    sections: list[tuple[str, Callable[[], list[str]]]] = [
        ("Run health", lambda: run_health(run)),
        ("T1: prompt-injection guardrails", lambda: injection_section(data_dir)),
        ("T2: permissions and hooks", lambda: permissions_section(data_dir)),
        ("T3: context management", lambda: context_section(data_dir)),
        (
            "T4: tracing, one problem found and fixed",
            lambda: kpi_write_section(data_dir),
        ),
        ("T5: self-check before filing", lambda: self_check_section(data_dir)),
        ("Real-model results (saved runs)", live_section),
    ]
    if key_path(data_dir).exists():
        sections.insert(
            1, ("Research: matching methods", lambda: matching_section(data_dir))
        )
    lines: list[str] = []
    for title, build in sections:
        try:
            body = build()
        except Exception as exc:  # reported in the scorecard, not raised
            body = [f"Not run on this data: {type(exc).__name__}: {str(exc)[:300]}"]
        lines += ["", f"## {title}", "", *body]
    return lines


def parse_overrides(items: Sequence[str]) -> dict[str, dict[str, Any]]:
    """`refs.max_cases=200` -> {"refs": {"max_cases": 200}}; values are read as JSON."""
    out: dict[str, dict[str, Any]] = {}
    for item in items:
        target, sep, raw = item.partition("=")
        step, dot, setting = target.partition(".")
        if not (sep and dot and step and setting):
            raise SystemExit(f"--set expects STEP.SETTING=VALUE, got {item!r}")
        try:
            value = json.loads(raw)
        except ValueError:
            value = raw
        out.setdefault(step, {})[setting] = value
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data" / "out")
    parser.add_argument("--results-out", type=Path, default=RESULTS)
    parser.add_argument("--out", type=Path, default=SCORECARD)
    parser.add_argument(
        "--no-experiments",
        action="store_true",
        help="pass-test tables only: skip the research and technique sections",
    )
    parser.add_argument(
        "--set",
        action="append",
        default=[],
        metavar="STEP.SETTING=VALUE",
        help="override one step setting for this run, e.g. refs.max_cases=200 (repeatable)",
    )
    args = parser.parse_args()
    data_dir = args.data_dir.resolve()

    run = run_usecase(
        USECASE,
        data_dir=data_dir,
        unattended=True,
        results_out=args.results_out,
        overrides=parse_overrides(args.set),
    )
    shown = data_dir.relative_to(ROOT) if data_dir.is_relative_to(ROOT) else data_dir
    lines = [
        "# Scorecard",
        "",
        f"- Data: `{shown.as_posix()}`",
        f"- Generated: {datetime.now(UTC):%Y-%m-%d %H:%M} UTC",
        f"- Run: {run.record.status}, {len(run.record.steps)} steps",
    ]
    if run.record.error:
        lines.append(f"- Error: {run.record.error}")
    if not args.results_out.exists():
        lines.append("- No results.json: the run failed or usecase.yaml has no results")
    elif not key_path(data_dir).exists():
        lines.append(
            "- No answer key at _key/answer_key.json: write it in data/generate.py"
        )
    else:
        results = load_results(args.results_out)
        key = load_key(data_dir)  # only after the run, and only here
        lines += [
            f"- Statement {key.statement}, seed {key.seed}; results statement "
            f"{results.statement}",
            f"- Cost ${results.cost_usd:.4f}, {results.model_calls} model calls, "
            f"{results.runtime_s:.1f}s",
            *(
                []
                if results.complete
                else ["- PARTIAL results (a step failed): " + "; ".join(results.errors)]
            ),
            "",
            "| Record type | Measure | Value |",
            "|---|---|---|",
        ]
        for record_type, key_records in key.records.items():
            got = as_dicts(results.records.get(record_type, []))
            ids = ID_FIELDS.get(record_type)
            if not ids:
                lines.append(
                    f"| {record_type} | not scored: set ID_FIELDS[{record_type!r}] "
                    "in research/eval.py | - |"
                )
                continue
            joined = join(key_records, got, ids)
            lines.append(f"| {record_type} | coverage | {joined.coverage:.1%} |")
            if got and joined.coverage == 0:
                lines.append(
                    f"| {record_type} | WARNING: no result matched a key record on "
                    f"{ids}; check the id fields and their values | - |"
                )
            lines.append(
                f"| {record_type} | with evidence | {evidence_rate(joined.results):.1%} |"
            )
            expected = (
                [f for f in key_records[0] if f not in ids] if key_records else []
            )
            predicted = {f for r in got for f in r}
            for field_name in expected:
                if field_name not in predicted:
                    lines.append(f"| {record_type} | {field_name} | not predicted |")
                    continue
                score = accuracy(joined, field_name)
                lines.append(f"| {record_type} | {field_name} accuracy | {score:.1%} |")
        if "deductions" in key.records and "deductions" in results.records:
            got_deductions = as_dicts(results.records["deductions"])
            lines += ["", "## Pass test", ""]
            lines += ["| Line | Value | Need | Result |", "|---|---|---|---|"]
            for line in pass_test(key.records["deductions"], got_deductions, data_dir):
                note = f" ({line.detail})" if line.detail else ""
                lines.append(
                    f"| {line.name} | {line.value} | {line.need} | "
                    f"{'PASS' if line.passed else 'FAIL'}{note} |"
                )
            lines += ["", "## Cases it must handle", ""]
            lines += tag_table(key.records["deductions"], got_deductions)
            lines += ["", "## Cases we got wrong", ""]
            lines += wrong_case_table(
                wrong_cases(key.records["deductions"], got_deductions, data_dir)
            )
    if args.results_out.exists() and not args.no_experiments:
        lines += extra_sections(run, data_dir)
    args.out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {args.out}")
    if run.record.status == "failed":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
