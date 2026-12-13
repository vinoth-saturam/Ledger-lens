"""research/scorecard.md as tables the Report screen can show.

`make eval` scores a run against the answer key and writes the scorecard; the service never
reads the key, it only reads that file. Only the validation part is taken: the accuracy
measures, the pass test, the tagged cases, the cases we got wrong and the run health. The
research comparisons and the technique experiments stay in the file.

A section the file does not have is simply left out, so an older or shorter scorecard shows
what it has.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from service.config import ROOT

SCORECARD = ROOT / "research" / "scorecard.md"
# The sections the Validation report shows, by their heading in the file ("" is the part before
# the first heading): the heading, the title each gets on screen, and a line saying what it is.
WANTED: tuple[tuple[str, str, str], ...] = (
    (
        "",
        "Accuracy against the answer key",
        "Share of the run's records that match the answer key, per field.",
    ),
    (
        "Pass test",
        "Pass test",
        "The five lines the judges compute from results.json, with the threshold each must reach.",
    ),
    (
        "Cases it must handle",
        "Cases it must handle",
        "The five tagged cases the statement lists, and how the system did on each.",
    ),
    (
        "Cases we got wrong",
        "Cases we got wrong",
        "Every deduction whose finding, reason, amount or route differs from the key, so none is hidden.",
    ),
    (
        "Run health",
        "Run health",
        "How often the agent and the model steps hit a cap, a time limit or a fallback.",
    ),
)


def stamp(path: Path | None = None) -> tuple[int, int] | None:
    """When the file last changed: a built report is kept until this changes."""
    try:
        found = (path or SCORECARD).stat()
    except OSError:
        return None
    return (found.st_mtime_ns, found.st_size)


def _cells(line: str) -> list[str]:
    return [c.strip().strip("`") for c in line.strip().strip("|").split("|")]


def _tables(lines: list[str]) -> list[tuple[list[str], list[list[str]]]]:
    """Every markdown table in a block of lines: its header, then its rows."""
    found: list[tuple[list[str], list[list[str]]]] = []
    i = 0
    while i < len(lines):
        if lines[i].lstrip().startswith("|") and i + 1 < len(lines):
            rule = lines[i + 1].replace("|", "").replace(":", "").replace(" ", "")
            if rule and set(rule) <= {"-"}:
                header = _cells(lines[i])
                rows: list[list[str]] = []
                i += 2
                while i < len(lines) and lines[i].lstrip().startswith("|"):
                    rows.append(_cells(lines[i]))
                    i += 1
                found.append((header, rows))
                continue
        i += 1
    return found


def _split(text: str) -> dict[str, list[str]]:
    parts: dict[str, list[str]] = {"": []}
    heading = ""
    for line in text.splitlines():
        if line.startswith("## "):
            heading = line[3:].strip()
            parts[heading] = []
        elif line.startswith("# ") and heading == "":
            continue
        else:
            parts[heading].append(line)
    return parts


def _bullets(lines: list[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in lines:
        if line.startswith("- "):
            body = line[2:].strip().replace("`", "")
            key, sep, value = body.partition(":")
            if sep and key in ("Data", "Generated", "Run"):
                out[key.lower()] = value.strip()
            elif body.startswith("Statement"):
                out["statement"] = body
    return out


def read(path: Path | None = None) -> dict[str, Any] | None:
    """The validation part of the scorecard, or None when `make eval` has not written one."""
    try:
        text = (path or SCORECARD).read_text("utf-8")
    except OSError:
        return None
    parts = _split(text)
    head = _bullets(parts[""])
    seed = re.search(r"seed (\d+)", head.get("statement", ""))
    sections: list[dict[str, Any]] = []
    for heading, title, note in WANTED:
        lines = parts.get(heading)
        if lines is None:
            continue
        tables = _tables(lines)
        if not tables and heading == "Cases we got wrong":
            # No table means nothing was wrong: say so rather than leave the section out
            said = next((ln.strip() for ln in lines if ln.strip()), "")
            sections.append(
                {
                    "heading": heading,
                    "title": title,
                    "text": f"{note} {said}".strip(),
                    "header": ["Deduction", "Tags", "Problem"],
                    "rows": [],
                }
            )
            continue
        if not tables:
            continue
        # Only the first table of a section: Run health's cost and time tables are not validation
        header, rows = tables[0]
        said = ""
        if heading == "Cases we got wrong":
            said = next(
                (
                    ln.strip()
                    for ln in lines
                    if ln.strip() and not ln.lstrip().startswith("|")
                ),
                "",
            )
        sections.append(
            {
                "heading": heading or "accuracy",
                "title": title,
                "text": f"{note} {said}".strip(),
                "header": header,
                "rows": rows,
            }
        )
    return {
        "data": head.get("data", ""),
        "generated": head.get("generated", ""),
        "run": head.get("run", ""),
        "seed": int(seed.group(1)) if seed else None,
        "sections": sections,
    }
