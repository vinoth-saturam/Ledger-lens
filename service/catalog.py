"""What the use case is, read from the repo so the app can never drift from it.

The flow comes from usecase.yaml, each step's description and settings from its block's
manifest.yaml, and the datasets from the folders under data/. The only things added here
are the statement's six stages and a plain title per step.
"""

from __future__ import annotations

import csv
import json
import re
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session

from service.config import LOCKED_SETTINGS, Config
from service.models import Dataset, SettingOverride
from usecase.run import ROOT, Step, UseCase, load_block, load_usecase

# Statement 3, "What it must do".
STAGES = [
    ("load", "Load", "Deductions, visits and sales into clean and KPI layers."),
    ("read", "Read agreements", "The terms of each agreement, including amendments."),
    ("match", "Match", "Each deduction to its agreement or agreements."),
    (
        "check",
        "Check the proof",
        "Finding, reason and disputable amount, with evidence.",
    ),
    ("file", "File", "Automatically within the limit; everything else to the analyst."),
    ("track", "Track", "The ledger of disputes, amounts and status."),
]

# step id -> (stage, title). A step added to usecase.yaml later shows under "check".
STEP_INFO = {
    "load": ("load", "Load the data"),
    "parse": ("read", "Read agreement files"),
    "extract": ("read", "Read unclear agreements"),
    "agreements": ("read", "Apply amendments"),
    "graph": ("read", "Build the knowledge graph"),
    "notes": ("check", "Read rep notes"),
    "kpis": ("check", "Measure compliance"),
    "match": ("match", "Match deductions"),
    "refs": ("match", "Read unclear references"),
    "rules": ("check", "Apply the finding rules"),
    "agent": ("check", "Agent reviews unclear cases"),
    "final": ("check", "Re-apply the rules"),
    "verify": ("check", "Check every citation"),
    "selfcheck": ("check", "Second opinion before filing"),
    "route": ("file", "Route by the filing limit"),
    "cap": ("file", "Cap filings per run"),
    "file": ("file", "File disputes"),
    "rollback": ("file", "Record how to undo"),
    "outcomes": ("track", "Update the ledger"),
    "forecast": ("track", "Forecast what held cases recover"),
    "roi": ("track", "Estimate promotion ROI"),
    "anomaly": ("track", "Flag unusual retailer deductions"),
    "visitplan": ("track", "Plan store visits"),
    "score": ("track", "Score expected recovery"),
    "opportunities": ("track", "Rank revenue opportunities"),
    "reorder": ("track", "Propose promotion reorder"),
    "passthrough": ("track", "Measure promotion pass-through"),
    # The insight steps (usecase/insights.yaml)
    "semantic": ("check", "Build the semantic layer"),
    "proposals": ("check", "Propose KPIs"),
    "approved": ("track", "Compute approved KPIs"),
    "recommend": ("track", "AI recommendations"),
}
INSIGHT_IDS = ("semantic", "proposals", "approved", "recommend")


def layers() -> dict[str, Any]:
    """blocks/layers.yaml: which blocks work anywhere (core), for one business area, or for one subject area."""
    found = yaml.safe_load((ROOT / "blocks" / "layers.yaml").read_text("utf-8"))
    return {k: found.get(k) or {} for k in ("core", "area", "subject")} | {
        "core": list(found.get("core") or [])
    }


def core_blocks() -> list[dict[str, Any]]:
    """The blocks that work in any use case, with what the Studio shows: manifest, ports and settings."""
    found = []
    # The insight steps are cards of their own on the canvas (sg-semantic and so on)
    own = {step.block for step in insight_steps(ROOT / "usecase" / "insights.yaml")}
    for name in layers()["core"]:
        if name in own:
            continue
        manifest = load_block(ROOT / "blocks", name).manifest
        found.append(
            {
                "block": manifest.name,
                "version": manifest.version,
                "description": manifest.description,
                "use_when": manifest.use_when,
                "not_for": manifest.not_for,
                "inputs": [p.model_dump() for p in manifest.inputs],
                "outputs": [p.model_dump() for p in manifest.outputs],
                "writes": manifest.writes,
                "settings": [
                    {"key": k, "description": v.description, "default": v.default}
                    for k, v in manifest.settings.items()
                ],
            }
        )
    return found


def usecase(config: Config) -> UseCase:
    return load_usecase(config.usecase_path)


def insight_steps(path: Path | None = None) -> list[Step]:
    """The semantic layer, KPI proposals, approved KPIs and AI recommendations (usecase/insights.yaml). They run after
    the evaluated pipeline's steps in the app and are not part of `make eval`."""
    found = yaml.safe_load(
        (path or ROOT / "usecase" / "insights.yaml").read_text("utf-8")
    )
    return [Step.model_validate(s) for s in found.get("steps", [])]


def all_steps(config: Config) -> list[Step]:
    """The pipeline's steps, then the insight steps."""
    return [*usecase(config).steps, *insight_steps()]


def _step_kind(step: Step, uses_model: bool) -> str:
    if step.block == "review_unclear_cases":
        return "agent"
    if uses_model:
        return "ai"
    if step.block in (
        "verify_evidence",
        "self_check_findings",
        "route_by_limits",
        "cap_filings_per_run",
    ):
        return "check"
    return "automated"


def overrides(db: Session) -> dict[str, dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}
    for row in db.scalars(select(SettingOverride)):
        found.setdefault(row.step_id, {})[row.key] = row.value
    return found


def _flow_step(
    config: Config,
    changed: dict[str, dict[str, Any]],
    step: Step,
    position: int,
    extension: bool,
) -> dict[str, Any]:
    blocks_dir = ROOT / "blocks"
    assert step.block is not None
    manifest = load_block(blocks_dir, step.block).manifest
    uses_model = (blocks_dir / step.block / "prompt.md").exists()
    stage, title = STEP_INFO.get(step.id, ("check", step.id.replace("_", " ")))
    settings = []
    for key, item in manifest.settings.items():
        configured = step.settings.get(key, item.default)
        mine = changed.get(step.id, {})
        settings.append(
            {
                "key": key,
                "description": item.description,
                "default": configured,
                "value": mine.get(key, configured),
                "overridden": key in mine,
                "locked": key in LOCKED_SETTINGS,
            }
        )
    needs = sorted(
        {
            match.group(1)
            for value in step.inputs.values()
            if isinstance(value, str)
            and (match := re.match(r"\$(\w+)", value)) is not None
        }
    )
    return {
        "id": step.id,
        "position": position,
        "stage": stage,
        "title": title,
        "kind": _step_kind(step, uses_model),
        "uses_model": uses_model,
        "extension": extension,
        "needs": needs,
        "block": manifest.name,
        "version": manifest.version,
        "description": manifest.description,
        "use_when": manifest.use_when,
        "not_for": manifest.not_for,
        "inputs": [p.model_dump() for p in manifest.inputs],
        "outputs": [p.model_dump() for p in manifest.outputs],
        "data_needed": manifest.data_needed,
        "writes": manifest.writes,
        "settings": settings,
    }


def flow(db: Session, config: Config) -> dict[str, Any]:
    """The pipeline's steps (`steps`: what make eval runs and the scorecard describes) and,
    apart, the insight steps the app adds after them (`extensions`)."""
    spec = usecase(config)
    changed = overrides(db)
    steps = [
        _flow_step(config, changed, step, position, False)
        for position, step in enumerate(spec.steps, start=1)
        if step.block is not None
    ]
    extensions = [
        _flow_step(config, changed, step, len(spec.steps) + i, True)
        for i, step in enumerate(insight_steps(), start=1)
        if step.block is not None
    ]
    return {
        "name": spec.name,
        "statement": spec.statement,
        "description": spec.description,
        "type": "Process Automation",
        "stages": [{"id": i, "title": t, "text": x} for i, t, x in STAGES],
        "steps": steps,
        "extensions": extensions,
    }


def flow_extensions(config: Config) -> list[dict[str, Any]]:
    """The insight steps as the Studio lists them (title, description, ports)."""
    changed: dict[str, dict[str, Any]] = {}
    return [
        _flow_step(config, changed, step, i, True)
        for i, step in enumerate(insight_steps(), start=1)
        if step.block is not None
    ]


def check_settings(
    config: Config, step_id: str, values: dict[str, Any]
) -> dict[str, Any]:
    """Validate changed settings against the block's own settings model."""
    step = next((s for s in all_steps(config) if s.id == step_id and s.block), None)
    if step is None or step.block is None:
        raise LookupError(f"no step {step_id!r}")
    loaded = load_block(ROOT / usecase(config).blocks_dir, step.block)
    for key in values:
        if key not in loaded.manifest.settings:
            raise ValueError(f"unknown setting {key!r}")
        if key in LOCKED_SETTINGS:
            raise ValueError(f"{key!r} protects a fixed rule and cannot be changed")
    merged = {k: v.default for k, v in loaded.manifest.settings.items()}
    merged.update(step.settings)
    merged.update(values)
    model = loaded.block.settings_model.model_validate(merged, strict=False)
    cleaned = model.model_dump(mode="json")
    for key in values:
        value = cleaned.get(key, values[key])
        if isinstance(value, int | float) and not isinstance(value, bool) and value < 0:
            raise ValueError(f"{key!r} cannot be negative")
    return {key: cleaned.get(key, values[key]) for key in values}


# --- datasets -------------------------------------------------------------------------


def dataset_dir(config: Config, dataset: Dataset) -> Path:
    path = (config.data_root / dataset.name).resolve()
    if path.parent != config.data_root.resolve():
        raise ValueError("a dataset is a folder directly under the data folder")
    return path


def count_rows(path: Path) -> int:
    with path.open(encoding="utf-8", newline="") as handle:
        return max(sum(1 for _ in csv.reader(handle)) - 1, 0)


def sync_datasets(db: Session, config: Config) -> list[Dataset]:
    """Register every Statement 3 data folder. The answer key is never opened."""
    found: dict[str, dict[str, Any]] = {}
    if config.data_root.is_dir():
        for folder in sorted(config.data_root.iterdir()):
            meta_file = folder / "meta.json"
            if not (meta_file.is_file() and (folder / "deductions.csv").is_file()):
                continue
            try:
                meta = json.loads(meta_file.read_text(encoding="utf-8"))
            except ValueError:
                continue
            if meta.get("statement") == 3:
                found[folder.name] = meta
    known = {d.name: d for d in db.scalars(select(Dataset))}
    for name, meta in found.items():
        folder = config.data_root / name
        limit = (meta.get("params") or {}).get("auto_file_limit_inr")
        row = known.get(name) or Dataset(name=name)
        changed = (
            name not in known
            or row.seed != meta.get("seed")
            or row.as_of_date != str(meta.get("as_of_date", ""))
        )
        if changed:
            counts = {p.stem: count_rows(p) for p in sorted(folder.glob("*.csv"))}
            counts["agreements"] = len(list((folder / "agreements").glob("*.md")))
            row.row_counts = counts
            row.quality = None
        row.seed = meta.get("seed")
        row.as_of_date = str(meta.get("as_of_date", ""))
        row.filing_limit = None if limit is None else Decimal(str(limit))
        row.available = True
        db.add(row)
    for name, row in known.items():
        if name not in found:
            row.available = False
    db.flush()
    return list(db.scalars(select(Dataset).order_by(Dataset.name)))


def read_row(path: Path, key: str, value: str) -> dict[str, str] | None:
    if not path.is_file():
        return None
    with path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            if row.get(key) == value:
                return row
    return None


def evidence_item(
    config: Config, dataset: Dataset, source: str, ident: str
) -> dict[str, Any] | None:
    """The row or the agreement file behind one citation."""
    folder = dataset_dir(config, dataset)
    if source == "agreements":
        if not re.fullmatch(r"[A-Za-z0-9_]+", ident):
            return None
        path = folder / "agreements" / f"{ident}.md"
        if not path.is_file():
            return None
        return {"source": source, "id": ident, "text": path.read_text("utf-8")}
    keys = {"deductions": "deduction_id", "visits": "visit_id", "stores": "store_id"}
    if source not in keys:
        return None
    row = read_row(folder / f"{source}.csv", keys[source], ident)
    return None if row is None else {"source": source, "id": ident, "row": row}
