"""Accept a Statement 3 dataset from another team before it becomes a runnable dataset."""

from __future__ import annotations

import csv
import datetime as dt
import json
import re
from pathlib import Path
from typing import Any

from blocks.load_tables.block import table_specs
from service.config import ROOT, Config
from usecase.run import load_block

ID = re.compile(r"^[0-9a-f]{32}$")
AGREEMENT = re.compile(r"^agreements/A\d{3}(?:_amend_[1-9]\d*)?\.md$")
MAX_FILE = 500 * 1024 * 1024


def required_csv() -> list[str]:
    """Read the names from the same manifest that drives Load the data."""
    manifest = load_block(ROOT / "blocks", "load_tables").manifest
    return [
        item.removeprefix("raw.") + ".csv"
        for item in manifest.data_needed
        if item.startswith("raw.")
    ]


def requirements() -> dict[str, Any]:
    return {
        "csv": required_csv(),
        "metadata": "meta.json",
        "documents": "agreements/*.md",
        "note": "Agreement originals and amendments are required as Markdown documents.",
    }


def draft_dir(config: Config, upload_id: str) -> Path:
    if not ID.fullmatch(upload_id):
        raise ValueError("No such upload")
    return config.data_root / ".uploads" / upload_id


def file_path(config: Config, upload_id: str, name: str) -> Path:
    if name not in (*required_csv(), "meta.json") and not AGREEMENT.fullmatch(name):
        raise ValueError("Choose a required CSV, meta.json, or an agreements/*.md file")
    return draft_dir(config, upload_id) / name


def check(folder: Path) -> dict[str, Any]:
    missing = [
        name for name in (*required_csv(), "meta.json") if not (folder / name).is_file()
    ]
    if missing:
        raise ValueError("Missing required files: " + ", ".join(missing))
    docs = sorted((folder / "agreements").glob("*.md"))
    originals = [p for p in docs if re.fullmatch(r"A\d{3}\.md", p.name)]
    if len(originals) < 120:
        raise ValueError(
            f"Upload all agreement originals in agreements/*.md (at least 120; found {len(originals)}), plus any amendments"
        )
    numbers = sorted(int(p.stem[1:]) for p in originals)
    if numbers != list(range(1, len(numbers) + 1)):
        raise ValueError(
            "Agreement original filenames must start at A001 and have no gaps"
        )
    amendments: dict[str, list[int]] = {}
    for path in docs:
        match = re.fullmatch(r"(A\d{3})_amend_([1-9]\d*)\.md", path.name)
        if match:
            amendments.setdefault(match[1], []).append(int(match[2]))
    for agreement, versions in amendments.items():
        if not (folder / "agreements" / f"{agreement}.md").is_file() or sorted(
            versions
        ) != list(range(1, len(versions) + 1)):
            raise ValueError(
                f"{agreement} needs its original and every amendment from 1 with no gaps"
            )
    try:
        meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
        if (
            not isinstance(meta, dict)
            or meta.get("statement") != 3
            or type(meta.get("seed")) is not int
        ):
            raise ValueError("meta.json must name statement 3 and an integer seed")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(meta["as_of_date"])):
            raise ValueError("as_of_date must be YYYY-MM-DD")
        dt.date.fromisoformat(meta["as_of_date"])
        limit = meta["params"]["auto_file_limit_inr"]
        if not isinstance(limit, (int, float)) or limit <= 0:
            raise ValueError("meta.json needs a positive auto_file_limit_inr")
    except (
        AttributeError,
        KeyError,
        TypeError,
        json.JSONDecodeError,
        UnicodeError,
    ) as exc:
        raise ValueError(
            "meta.json needs statement, seed, as_of_date, and params.auto_file_limit_inr"
        ) from exc
    except ValueError as exc:
        raise ValueError(f"Invalid meta.json: {exc}") from exc
    headers = {
        name + ".csv": {col.name for col in table.cols}
        for name, table in table_specs(None).items()
    }
    for name in required_csv():
        try:
            with (folder / name).open(encoding="utf-8-sig", newline="") as handle:
                got = set(next(csv.reader(handle)))
        except (UnicodeError, StopIteration, csv.Error) as exc:
            raise ValueError(f"{name} needs a UTF-8 header row") from exc
        absent = sorted(headers[name] - got)
        if absent:
            raise ValueError(f"{name} is missing columns: {', '.join(absent)}")
    return {
        "csv": required_csv(),
        "agreements": len(docs),
        "originals": len(originals),
        "amendments": len(docs) - len(originals),
        "asOf": meta["as_of_date"],
    }
