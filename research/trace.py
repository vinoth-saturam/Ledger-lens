"""T4: a trace of one run: a span per block, per agent step and per model call.

Everything comes from the run record (`runs/<id>.json`): seconds per block, and for each
model call its purpose, tokens and cost. The record has no per-call latency, so
`time_calls(model)` wraps a model to time each call; pass its `latencies` to
`spans_from_record`. Offline runs make no model calls, so only the block spans are filled.

    python -m research.trace                    # the newest record in runs/
    python -m research.trace --record runs/<id>.json
"""

from __future__ import annotations

import argparse
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from contract.model import Model
from contract.record import RunRecord

ROOT = Path(__file__).resolve().parents[1]
AGENT_STEP = re.compile(r"^agent step (\d+)")


@dataclass
class Span:
    level: str  # block | agent_step | call
    name: str
    seconds: float | None
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    parent: str = ""


def time_calls(model: Model) -> list[float]:
    """Time every successful call of `model`. The list grows in call order, one entry
    per entry of `model.calls`."""
    latencies: list[float] = []
    original = model._call

    def timed(*args: Any, **kwargs: Any) -> Any:
        started = time.perf_counter()
        reply = original(*args, **kwargs)
        latencies.append(time.perf_counter() - started)
        return reply

    model._call = timed  # type: ignore[method-assign]
    return latencies


def spans_from_record(
    record: RunRecord, latencies: list[float] | None = None
) -> list[Span]:
    spans: list[Span] = []
    unused = list(latencies or [])
    for step in record.steps:
        if step.record is None:
            continue
        name = f"{step.step_id} ({step.block})"
        calls = step.record.model_calls
        spans.append(
            Span(
                "block",
                name,
                step.seconds,
                sum(c.input_tokens for c in calls),
                sum(c.output_tokens for c in calls),
                step.record.cost_usd,
            )
        )
        for c in calls:
            seconds = unused.pop(0) if unused else None
            m = AGENT_STEP.match(c.purpose)
            spans.append(
                Span(
                    "agent_step" if m else "call",
                    c.purpose or "(no purpose)",
                    seconds,
                    c.input_tokens,
                    c.output_tokens,
                    c.cost_usd,
                    parent=name,
                )
            )
    return spans


def agent_cases(spans: list[Span]) -> list[dict[str, Any]]:
    """Agent steps grouped into cases: a new case starts at 'agent step 1'."""
    cases: list[dict[str, Any]] = []
    for s in spans:
        m = AGENT_STEP.match(s.name)
        if s.level != "agent_step" or m is None:
            continue
        if m.group(1) == "1" or not cases:
            cases.append({"steps": 0, "tokens": 0, "cost_usd": 0.0, "seconds": 0.0})
        c = cases[-1]
        c["steps"] += 1
        c["tokens"] += s.input_tokens + s.output_tokens
        c["cost_usd"] += s.cost_usd
        c["seconds"] += s.seconds or 0.0
    return cases


def format_trace(spans: list[Span], top: int = 5) -> list[str]:
    blocks = sorted(
        (s for s in spans if s.level == "block"),
        key=lambda s: -(s.seconds or 0.0),
    )
    total = sum(s.seconds or 0.0 for s in blocks) or 1.0
    lines = [
        "| Step (block) | Seconds | Share of run | Model tokens | Cost (USD) |",
        "|---|---|---|---|---|",
    ]
    for s in blocks[:top]:
        lines.append(
            f"| {s.name} | {s.seconds:.2f} | {(s.seconds or 0) / total:.0%} | "
            f"{s.input_tokens + s.output_tokens} | {s.cost_usd:.4f} |"
        )
    rest = blocks[top:]
    if rest:
        lines.append(
            f"| {len(rest)} other steps | {sum(s.seconds or 0 for s in rest):.2f} | "
            f"{sum(s.seconds or 0 for s in rest) / total:.0%} | "
            f"{sum(s.input_tokens + s.output_tokens for s in rest)} | "
            f"{sum(s.cost_usd for s in rest):.4f} |"
        )
    lines.append(f"| **whole run** | {total:.2f} | 100% | | |")
    calls = [s for s in spans if s.level in ("call", "agent_step")]
    if not calls:
        lines += [
            "",
            "No model calls in this run, so there are no call or agent-step spans.",
        ]
        return lines
    cases = agent_cases(spans)
    lines += [
        "",
        f"{len(calls)} model calls, {sum(s.input_tokens + s.output_tokens for s in calls)} "
        f"tokens, ${sum(s.cost_usd for s in calls):.4f}.",
    ]
    if cases:
        lines += [
            "",
            "| Agent case | Steps | Tokens | Cost (USD) | Seconds |",
            "|---|---|---|---|---|",
        ]
        lines += [
            f"| {i} | {c['steps']} | {c['tokens']} | {c['cost_usd']:.4f} | "
            f"{c['seconds']:.1f} |"
            for i, c in enumerate(cases, 1)
        ]
    slow = sorted(calls, key=lambda s: -(s.seconds or 0.0))[:top]
    lines += [
        "",
        "| Slowest calls | Seconds | Tokens | Cost (USD) |",
        "|---|---|---|---|",
    ]
    lines += [
        f"| {s.parent}: {s.name} | "
        f"{'n/a' if s.seconds is None else f'{s.seconds:.2f}'} | "
        f"{s.input_tokens + s.output_tokens} | {s.cost_usd:.4f} |"
        for s in slow
    ]
    return lines


def newest_record(runs_dir: Path = ROOT / "runs") -> Path:
    return max(runs_dir.glob("20*.json"), key=lambda p: p.stat().st_mtime)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", type=Path, default=None)
    args = parser.parse_args()
    path = args.record or newest_record()
    record = RunRecord.model_validate_json(path.read_text(encoding="utf-8"))
    print(f"Trace of {path.name}\n")
    print("\n".join(format_trace(spans_from_record(record))))


if __name__ == "__main__":
    main()
