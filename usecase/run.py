"""Run a use case: a chain of blocks described in a usecase.yaml.

    python -m usecase.run usecase/usecase.yaml [--dry-run | --no-dry-run]
        [--data-dir DIR] [--approve auto|ask] [--unattended] [--results-out PATH]

A dry run is the default: blocks read, think and build the run's own clean and
kpi tables (the store is in memory and discarded afterwards), but nothing leaves
the run: outbox files are recorded as planned, not written, and approval steps are
recorded as "pending approval" without asking. A live run (--no-dry-run) asks on the terminal, or approves
automatically with --approve auto (recorded). --unattended is what `make eval`
uses: a dry run that never waits for input. --results-out writes results.json
from the `results:` mapping. Each run writes a record to runs/<timestamp>.json
and adds a line to runs/spend.csv, so the team can see its total model spend.

A run fails (exit code 1) when the data dir is missing or empty, or when a step
fails. If a step fails, results.json is still written with whatever the earlier
steps produced, marked "complete": false.

usecase.yaml
    name: my_use_case
    statement: 3                    # your problem statement number
    blocks_dir: blocks              # paths are relative to the repo root
    data_dir: data/out              # --data-dir overrides it
    graph: "{data_dir}/graph.json"  # optional; a missing file means no graph
    outbox: outbox
    steps:
      - id: reviews                 # a block step
        block: read_reviews
        settings: {limit: 100}
      - id: themes
        block: tag_theme
        inputs: {reviews: $reviews.reviews}   # $<step id>.<output field>
      - id: ok_to_send              # an approval step
        type: approval
        message: Send the summary?
      - id: tell                    # a step that follows others on a condition
        block: notify_email
        after:                      # success (default), failure or completion
          - {step: themes, when: completion}
        carry: true                 # fill its inputs from the steps it follows

A flow without `after` runs in the order listed and stops at the first failure. Once any
step has `after`, the steps run as a graph (like Azure Data Factory's activity
dependencies): a step runs when every step it follows ended the way its condition says
(`success`: ok, `failure`: failed, `completion`: either, `true` / `false`: ok and the
step's `passed` output is yes / no); otherwise it is skipped. A
failure no longer stops the run, but the run still ends as failed.
    results:                        # record type -> a list output of a step
      reviews: $themes.results
"""

from __future__ import annotations

import argparse
import csv
import importlib
import sys
import time
import traceback
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from contract.block import Block, BlockContext  # noqa: E402
from contract.graph import Graph  # noqa: E402
from contract.manifest import Manifest, load_manifest  # noqa: E402
from contract.model import Model  # noqa: E402
from contract.record import (  # noqa: E402
    ApprovalRecord,
    RunRecord,
    StepRecord,
    new_run_id,
    write_run_record,
)
from contract.scoring import ResultRecord, Results, write_results  # noqa: E402
from contract.store import Outbox, Store  # noqa: E402
from usecase.model_guard import guarded_model  # noqa: E402

ApproveMode = Literal["auto", "ask"]


When = Literal["success", "failure", "completion", "true", "false"]


class Dependency(BaseModel):
    """A step this one follows, and the outcome that lets it run."""

    model_config = ConfigDict(extra="forbid")

    step: str
    when: When = "success"


class Step(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    type: Literal["block", "approval"] = "block"
    block: str | None = None
    settings: dict[str, Any] = Field(default_factory=dict)
    inputs: dict[str, Any] = Field(default_factory=dict)
    message: str = ""
    # None: follows the step listed before it, on success. [] starts the flow.
    after: list[Dependency] | None = None
    # Fill the inputs this step does not list from the steps it follows (see _carried).
    carry: bool = False

    @field_validator("after", mode="before")
    @classmethod
    def _short(cls, value: Any) -> Any:
        """A bare step id means on success."""
        if isinstance(value, list):
            return [{"step": v} if isinstance(v, str) else v for v in value]
        return value

    @model_validator(mode="after")
    def _check(self) -> Step:
        if self.type == "block" and not self.block:
            raise ValueError(f"step {self.id!r} needs a block name")
        if self.type == "approval" and not self.message:
            raise ValueError(f"approval step {self.id!r} needs a message")
        return self


class UseCase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    statement: int = 0
    description: str = ""
    blocks_dir: str = "blocks"
    data_dir: str = "data/out"
    graph: str | None = None
    outbox: str = "outbox"
    runs_dir: str = "runs"
    steps: list[Step] = Field(default_factory=list)
    results: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _order(self) -> UseCase:
        """A step may only follow a step listed before it, so the flow has no loop."""
        before: set[str] = set()
        for step in self.steps:
            for dep in step.after or []:
                if dep.step not in before:
                    raise ValueError(
                        f"step {step.id!r} follows {dep.step!r}, which is not listed before it"
                    )
            before.add(step.id)
        return self


@dataclass
class LoadedBlock:
    block: Block[Any, Any]
    manifest: Manifest


@dataclass
class RunResult:
    record: RunRecord
    outputs: dict[str, BaseModel] = field(default_factory=dict)
    record_path: Path | None = None
    results: Results | None = None
    results_path: Path | None = None
    pricing: dict[str, object] = field(default_factory=dict)  # price used for the cost


def load_usecase(path: Path) -> UseCase:
    return UseCase.model_validate(
        yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    )


def load_block(blocks_dir: Path, name: str) -> LoadedBlock:
    """Import blocks_dir/<name>/block.py and find the Block class called <name>."""
    folder = (blocks_dir / name).resolve()
    if not (folder / "block.py").exists():
        raise FileNotFoundError(f"no block.py in {folder}")
    manifest = load_manifest(folder / "manifest.yaml")
    module = importlib.import_module(
        ".".join((*folder.relative_to(ROOT).parts, "block"))
    )
    found = [
        obj
        for obj in vars(module).values()
        if isinstance(obj, type)
        and issubclass(obj, Block)
        and obj is not Block
        and getattr(obj, "name", None) == name
    ]
    if len(found) != 1:
        raise LookupError(
            f"{folder}/block.py must define one Block with name = {name!r}"
        )
    return LoadedBlock(block=found[0](), manifest=manifest)


def _resolve(value: Any, outputs: dict[str, BaseModel]) -> Any:
    """'$step.field' becomes that output field; anything else is a literal."""
    if not (isinstance(value, str) and value.startswith("$")):
        return value
    step_id, _, field_name = value[1:].partition(".")
    if step_id not in outputs:
        raise KeyError(f"{value}: no earlier step with id {step_id!r} produced output")
    dumped = outputs[step_id].model_dump()
    if not field_name:
        return dumped
    if field_name not in dumped:
        raise KeyError(f"{value}: step {step_id!r} has no output field {field_name!r}")
    return dumped[field_name]


def _merge_settings(
    manifest: Manifest, step: Step, override: dict[str, Any]
) -> dict[str, Any]:
    settings = {key: spec.default for key, spec in manifest.settings.items()}
    for key, value in {**step.settings, **override}.items():
        if key not in settings:
            raise KeyError(
                f"step {step.id!r}: unknown setting {key!r} for block {manifest.name!r} "
                f"(known: {sorted(settings)})"
            )
        settings[key] = value
    return settings


def _met(when: When, outcome: str | None, output: BaseModel | None = None) -> bool:
    """Whether a step that ended with `outcome` lets a step that follows it on `when` run.

    `true` and `false` follow a step that answers a question: it succeeded and its
    output's `passed` is yes or no (a step with no `passed` lets neither run)."""
    if when == "success":
        return outcome == "ok"
    if when == "failure":
        return outcome == "failed"
    if when in ("true", "false"):
        passed = getattr(output, "passed", None)
        return (
            outcome == "ok" and isinstance(passed, bool) and passed == (when == "true")
        )
    return outcome in ("ok", "failed")


def _parents(steps: list[Step], index: int) -> list[Dependency]:
    step = steps[index]
    if step.after is not None:
        return step.after
    return [Dependency(step=steps[index - 1].id)] if index else []


def _carried(
    model_cls: type[BaseModel],
    given: dict[str, Any],
    parents: dict[str, list[Dependency]],
    start: list[Dependency],
    outputs: dict[str, BaseModel],
    outcomes: dict[str, str],
    errors: dict[str, str],
) -> dict[str, Any]:
    """Inputs a step takes from the steps before it, by field name, nearest first.

    Two run facts are always available: `failed` (a step it follows failed) and `error`
    (what that step said). They are used only when no earlier output has that name.
    """
    order: list[str] = []
    queue = [d.step for d in start]
    while queue:
        sid = queue.pop(0)
        if sid not in order:
            order.append(sid)
            queue += [d.step for d in parents.get(sid, [])]
    direct = [d.step for d in start]
    facts = {
        "failed": any(outcomes.get(s) == "failed" for s in direct),
        "error": "; ".join(errors[s] for s in direct if outcomes.get(s) == "failed"),
    }
    found: dict[str, Any] = {}
    for name in model_cls.model_fields:
        if name in given:
            continue
        for sid in order:
            output = outputs.get(sid)
            if output is not None and name in type(output).model_fields:
                found[name] = output.model_dump()[name]
                break
        else:
            if name in facts:
                found[name] = facts[name]
    return {k: v for k, v in found.items() if v is not None}


def _approve(
    question: str, *, mode: ApproveMode, dry_run: bool, ask: Callable[[str], str] | None
) -> ApprovalRecord:
    if dry_run:
        return ApprovalRecord(question=question, approved=None, how="pending")
    if mode == "auto":
        return ApprovalRecord(question=question, approved=True, how="auto")
    if ask is None:
        if not sys.stdin.isatty():
            return ApprovalRecord(question=question, approved=False, how="no_terminal")
        ask = input
    answer = ask(f"  APPROVAL: {question} [y/N] ").strip().lower()
    return ApprovalRecord(
        question=question, approved=answer in ("y", "yes"), how="terminal"
    )


def _prefixed(log: Callable[[str], None], prefix: str) -> Callable[[str], None]:
    return lambda line: log(prefix + line)


def _summary_line(index: int, total: int, step: StepRecord) -> str:
    label = step.block or "approval"
    line = f"[{index}/{total}] {step.step_id:<14} {label:<24} {step.status:<7}"
    if step.record:
        r = step.record
        planned = sum(1 for w in r.writes if w.kind.startswith("planned"))
        line += (
            f" {step.seconds:5.2f}s reads={len(r.reads)} writes={len(r.writes) - planned}"
            f" planned={planned} model_calls={len(r.model_calls)}"
            f" cost=${r.cost_usd:.4f} decisions={len(r.decisions)}"
        )
    if step.approval:
        how = step.approval.how
        line += (
            " (pending approval: dry run, not asked)"
            if how == "pending"
            else f" ({how})"
        )
    return line


def run_usecase(
    usecase_path: Path,
    *,
    data_dir: Path | None = None,
    dry_run: bool = True,
    approve: ApproveMode = "ask",
    model: Model | None | Literal["from_env"] = "from_env",
    overrides: dict[str, dict[str, Any]] | None = None,
    write_record: bool = True,
    runs_dir: Path | None = None,
    log: Callable[[str], None] = print,
    ask: Callable[[str], str] | None = None,
    unattended: bool = False,
    results_out: Path | None = None,
    on_store: Callable[[Store], None] | None = None,
) -> RunResult:
    """Run every step in order. Used by the CLI and by research/eval.py.

    overrides: {step_id: {setting: value}} applied on top of usecase.yaml.
    unattended: dry run only, never waits for input (make eval).
    results_out: write results.json there (from `results:` in usecase.yaml).
    on_store: called after the last step, to read the run's tables before the
        in-memory store is discarded (the web app keeps the KPI tables this way).
    """
    if unattended and not dry_run:
        raise ValueError("an unattended run is always a dry run")
    run_started = time.perf_counter()
    if results_out is not None and results_out.exists():
        results_out.unlink()  # never leave a stale results.json behind
    usecase = load_usecase(usecase_path)
    data_dir = (data_dir if data_dir is not None else ROOT / usecase.data_dir).resolve()
    overrides = overrides or {}
    if model == "from_env":
        model = guarded_model()

    log(
        f"Use case: {usecase.name}  ({'DRY RUN, nothing is written' if dry_run else 'LIVE'})"
    )
    if model is None:
        log(
            "Model: none configured (MODEL_PROVIDER unset). Running offline; "
            "blocks that use a model fall back to their offline method."
        )
    else:
        log(
            f"Model: {model.label}, budget ${model.budget.cap_usd:.2f}, price "
            f"${model.price_in_per_mtok:g} in / ${model.price_out_per_mtok:g} out per million tokens"
        )
        if model.price_note:
            log(f"  note: {model.price_note}")

    record = RunRecord(
        run_id=new_run_id(),
        usecase=usecase.name,
        started_at=datetime.now(UTC),
        dry_run=dry_run,
        unattended=unattended,
        approve_mode=approve,
        model=model.label if model else "offline",
        data_dir=str(data_dir),
    )
    result = RunResult(record=record, pricing=model_pricing(model))

    store = Store(dry_run=dry_run)
    loaded: list[str] = []
    if data_dir.is_dir():
        loaded = store.load_dir(data_dir)
        log(f"Data: {data_dir} -> {', '.join(loaded) or 'no data files'}")
    if not loaded:
        # A typo in DATA_DIR must not produce an empty results.json and exit 0.
        problem = "does not exist" if not data_dir.is_dir() else "has no data files"
        log(f"Data: {data_dir} {problem}. Check DATA_DIR, or run `make data` first.")
        record.status = "failed"
        record.error = f"data dir {problem}: {data_dir}"
        return _finish(result, usecase, runs_dir, write_record, log, total=0)
    graph = None
    if usecase.graph:
        graph_path = Path(usecase.graph.format(data_dir=data_dir))
        graph_path = graph_path if graph_path.is_absolute() else ROOT / graph_path
        if graph_path.exists():
            graph = Graph.load(graph_path)
            log(f"Graph: {graph_path} ({len(graph)} nodes)")
        else:
            # Another team's data may not include a graph file: run without one.
            log(f"Graph: {graph_path} not found; running without a graph")
    outbox = Outbox(ROOT / usecase.outbox, dry_run=dry_run)

    if not usecase.steps:
        log("No steps yet: add blocks to the steps list in your usecase.yaml.")

    total = len(usecase.steps)
    approved_by_previous = False
    # A flow where any step says what it follows runs as a graph: a failure does not stop it.
    graph_mode = any(s.after is not None for s in usecase.steps)
    parents = {s.id: _parents(usecase.steps, i) for i, s in enumerate(usecase.steps)}
    outcomes: dict[str, str] = {}
    errors: dict[str, str] = {}
    for index, step in enumerate(usecase.steps, start=1):
        started = time.perf_counter()
        if graph_mode and not all(
            _met(d.when, outcomes.get(d.step), result.outputs.get(d.step))
            for d in parents[step.id]
        ):
            outcomes[step.id] = "skipped"
            step_record = StepRecord(
                step_id=step.id,
                kind=step.type,
                block=step.block,
                status="skipped",
            )
            record.steps.append(step_record)
            log(_summary_line(index, total, step_record))
            continue
        if step.type == "approval":
            answer = _approve(step.message, mode=approve, dry_run=dry_run, ask=ask)
            step_record = StepRecord(
                step_id=step.id,
                kind="approval",
                status=_approval_status(answer),
                approval=answer,
            )
            record.steps.append(step_record)
            log(_summary_line(index, total, step_record))
            outcomes[step.id] = step_record.status
            if answer.approved is False:
                if record.status == "ok":
                    record.status = "stopped"
                if graph_mode:
                    continue
                break
            approved_by_previous = True
            continue

        assert step.block is not None
        gate: ApprovalRecord | None = None
        ctx: BlockContext | None = None
        try:
            loaded_block = load_block(ROOT / usecase.blocks_dir, step.block)
            manifest = loaded_block.manifest
            if manifest.needs_approval and not approved_by_previous:
                question = (
                    f"Run {manifest.name}? It writes: {', '.join(manifest.writes)}"
                )
                answer = gate = _approve(
                    question, mode=approve, dry_run=dry_run, ask=ask
                )
                if answer.approved is False:
                    step_record = StepRecord(
                        step_id=step.id,
                        kind="block",
                        block=step.block,
                        status="denied",
                        approval=answer,
                    )
                    record.steps.append(step_record)
                    log(_summary_line(index, total, step_record))
                    outcomes[step.id] = "denied"
                    if record.status == "ok":
                        record.status = "stopped"
                    if graph_mode:
                        continue
                    break
            settings = _merge_settings(manifest, step, overrides.get(step.id, {}))
            given = {
                key: _resolve(value, result.outputs)
                for key, value in step.inputs.items()
            }
            if step.carry:
                given |= _carried(
                    loaded_block.block.input_model,
                    given,
                    parents,
                    parents[step.id],
                    result.outputs,
                    outcomes,
                    errors,
                )
            inputs = loaded_block.block.input_model.model_validate(given)
            ctx = BlockContext(
                store=store,
                graph=graph,
                model=model,
                settings=settings,
                dry_run=dry_run,
                log=_prefixed(log, f"    {step.block}: "),
                outbox=outbox,
                block_name=manifest.name,
                block_version=manifest.version,
            )
            block_result = loaded_block.block.run(inputs, ctx)
            output = block_result.output
            if not isinstance(output, loaded_block.block.output_model):
                raise TypeError(
                    f"{step.block} returned {type(output).__name__}, "
                    f"expected {loaded_block.block.output_model.__name__}"
                )
            result.outputs[step.id] = output
            step_record = StepRecord(
                step_id=step.id,
                kind="block",
                block=step.block,
                settings=settings,
                status="ok",
                seconds=round(time.perf_counter() - started, 3),
                record=block_result.record,
                approval=gate,
            )
        except Exception as exc:
            step_record = StepRecord(
                step_id=step.id,
                kind="block",
                block=step.block,
                status="failed",
                seconds=round(time.perf_counter() - started, 3),
                # What the block did before it failed, so its model calls and
                # cost still count.
                record=ctx.record() if ctx is not None else None,
                error="".join(traceback.format_exception_only(exc)).strip(),
            )
            record.steps.append(step_record)
            log(_summary_line(index, total, step_record))
            log(f"    error: {step_record.error}")
            record.status = "failed"
            outcomes[step.id] = "failed"
            errors[step.id] = step_record.error or ""
            if graph_mode:
                continue
            break
        record.steps.append(step_record)
        log(_summary_line(index, total, step_record))
        outcomes[step.id] = "ok"
        approved_by_previous = False

    if on_store is not None:
        on_store(store)
    _totals(record)
    if usecase.results or results_out is not None:
        result.results = _collect_results(usecase, result.outputs, record, log)
        result.results.runtime_s = round(time.perf_counter() - run_started, 3)
        if results_out is not None:
            result.results_path = write_results(result.results, results_out)
            counts = {k: len(v) for k, v in result.results.records.items()}
            partial = "" if result.results.complete else " (PARTIAL: a step failed)"
            log(f"Results: {results_out} {counts}{partial}")

    if result.outputs and record.status != "failed":
        last = list(result.outputs.values())[-1]
        summary = getattr(last, "summary", None)
        if isinstance(summary, str) and summary:
            log("\n" + summary.rstrip() + "\n")
    return _finish(result, usecase, runs_dir, write_record, log, total=total)


def _totals(record: RunRecord) -> None:
    record.finished_at = datetime.now(UTC)
    block_records = [s.record for s in record.steps if s.record]
    record.total_cost_usd = round(sum(r.cost_usd for r in block_records), 6)
    record.total_model_calls = sum(len(r.model_calls) for r in block_records)


def _finish(
    result: RunResult,
    usecase: UseCase,
    runs_dir: Path | None,
    write_record: bool,
    log: Callable[[str], None],
    *,
    total: int,
) -> RunResult:
    """Write the run record and the spend line, and log the last line."""
    record = result.record
    if record.finished_at is None:
        _totals(record)
    if write_record:
        folder = runs_dir if runs_dir is not None else ROOT / usecase.runs_dir
        result.record_path = write_run_record(record, folder)
        _log_spend(record, folder, result.pricing)
    log(
        f"Run {record.status}: {len(record.steps)}/{total} steps, "
        f"{record.total_model_calls} model calls, ${record.total_cost_usd:.4f}"
        + (f", record {result.record_path}" if result.record_path else "")
    )
    return result


SPEND_COLUMNS = [
    "run_id",
    "usecase",
    "model",
    "status",
    "model_calls",
    "cost_usd",
    "input_tokens",
    "output_tokens",
    "price_in_per_mtok",
    "price_out_per_mtok",
    "price_is_placeholder",
]


def model_pricing(model: Model | None) -> dict[str, object]:
    """The price a run counted its cost at: dollars per million tokens, and whether it
    is the placeholder used when MODEL_PRICE_PER_MTOK is not set."""
    if model is None:
        return {
            "price_in_per_mtok": 0.0,
            "price_out_per_mtok": 0.0,
            "placeholder": False,
        }
    return {
        "price_in_per_mtok": model.price_in_per_mtok,
        "price_out_per_mtok": model.price_out_per_mtok,
        "placeholder": bool(model.price_note),
    }


def run_tokens(record: RunRecord) -> tuple[int, int]:
    """Input and output tokens over every model call of a run."""
    calls = [c for s in record.steps if s.record for c in s.record.model_calls]
    return sum(c.input_tokens for c in calls), sum(c.output_tokens for c in calls)


def append_spend_row(runs_dir: Path, row: list[object]) -> None:
    """Add one line to runs/spend.csv. An older file with fewer columns is widened first."""
    path = runs_dir / "spend.csv"
    runs_dir.mkdir(parents=True, exist_ok=True)
    if path.exists():
        with path.open(newline="", encoding="utf-8") as handle:
            rows = list(csv.reader(handle))
        if rows and rows[0] != SPEND_COLUMNS:
            width = len(SPEND_COLUMNS)
            rows = [SPEND_COLUMNS] + [r + [""] * (width - len(r)) for r in rows[1:]]
            with path.open("w", newline="", encoding="utf-8") as handle:
                csv.writer(handle).writerows(rows)
    new = not path.exists()
    with path.open("a", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        if new:
            writer.writerow(SPEND_COLUMNS)
        writer.writerow(row)


def _log_spend(record: RunRecord, runs_dir: Path, pricing: dict[str, object]) -> None:
    """Add one line per run to runs/spend.csv: the team's running model spend."""
    tokens_in, tokens_out = run_tokens(record)
    append_spend_row(
        runs_dir,
        [
            record.run_id,
            record.usecase,
            record.model,
            record.status,
            record.total_model_calls,
            f"{record.total_cost_usd:.6f}",
            tokens_in,
            tokens_out,
            pricing.get("price_in_per_mtok", 0.0),
            pricing.get("price_out_per_mtok", 0.0),
            "yes" if pricing.get("placeholder") else "no",
        ],
    )


def _approval_status(answer: ApprovalRecord) -> Literal["ok", "denied", "pending"]:
    if answer.approved is None:
        return "pending"
    return "ok" if answer.approved else "denied"


def _collect_results(
    usecase: UseCase,
    outputs: dict[str, BaseModel],
    record: RunRecord,
    log: Callable[[str], None],
) -> Results:
    """Build results.json from `results:` ({record_type: $step.field}).

    A record type whose step did not run (the run failed earlier) or whose output
    is not valid is written as an empty list, and the reason goes into `errors`.
    """
    if not usecase.results:
        log("Results: usecase.yaml has no `results:` mapping; writing no records")
    records: dict[str, list[ResultRecord]] = {}
    errors = [f"step {s.step_id}: {s.error}" for s in record.steps if s.error]
    if record.error:
        errors.append(record.error)
    for record_type, ref in usecase.results.items():
        try:
            value = _resolve(ref, outputs)
            if not isinstance(value, list):
                raise TypeError(f"{ref} is not a list")
            records[record_type] = [ResultRecord.model_validate(v) for v in value]
        except Exception as exc:
            records[record_type] = []
            errors.append(f"results.{record_type}: {exc}")
            log(f"Results: results.{record_type} is empty: {exc}")
    if any(e.startswith("results.") for e in errors):
        record.status = "failed"
    return Results(
        statement=usecase.statement,
        records=records,
        cost_usd=record.total_cost_usd,
        runtime_s=0.0,
        model_calls=record.total_model_calls,
        complete=record.status != "failed",
        errors=errors,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run a use case (dry run by default).")
    parser.add_argument("usecase", type=Path, help="path to usecase.yaml")
    parser.add_argument(
        "--dry-run",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="refuse and record every write (default); --no-dry-run to really write",
    )
    parser.add_argument("--data-dir", type=Path, default=None)
    parser.add_argument("--approve", choices=["auto", "ask"], default="ask")
    parser.add_argument(
        "--unattended",
        action="store_true",
        help="dry run that never waits for input (what make eval uses)",
    )
    parser.add_argument("--results-out", type=Path, default=None)
    args = parser.parse_args(argv)
    if args.unattended and not args.dry_run:
        parser.error("--unattended is always a dry run; drop --no-dry-run")
    result = run_usecase(
        args.usecase,
        data_dir=args.data_dir,
        dry_run=args.dry_run,
        approve=args.approve,
        unattended=args.unattended,
        results_out=args.results_out,
    )
    return 1 if result.record.status == "failed" else 0


if __name__ == "__main__":
    raise SystemExit(main())
