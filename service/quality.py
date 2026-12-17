"""Basic data quality checks on a dataset, before a run uses it, and a verdict: is it fit for this use case?

The row checks are the ones a run makes: the `load_tables` block is run on the folder, and what it would keep out is
sorted into the usual quality dimensions. So the verdict never disagrees with what the run does. Nothing is changed
in the folder, no model is called, and the answer key is never read (the store refuses to).
"""

from __future__ import annotations

import datetime as dt
import re
from pathlib import Path
from threading import Lock
from typing import Any

from contract.block import make_context
from contract.store import Store
from service import upload_data
from service.config import ROOT
from usecase.run import load_block

# Above this share of a table's rows lost to one kind of problem, the dataset is not fit to use
MAX_LOST_SHARE = 0.10
# Sales are supporting evidence only (they never decide a finding), so losing them is never a blocker
SUPPORTING = {"sales_weekly"}
# The sizes Statement 3 asks for
MINIMUM = {
    "retailers": 8,
    "stores": 400,
    "products": 150,
    "deductions": 600,
    "visits": 3000,
}
EXAMPLES = 6
# One check at a time: each holds a whole dataset in memory
_ONE = Lock()

# (id, title, what it checks, which of load_tables' problems belong to it). The first match takes a problem
ROW_CHECKS: tuple[tuple[str, str, str, str], ...] = (
    ("completeness", "Completeness", "Every required value is filled in", r"^missing$"),
    ("uniqueness", "Uniqueness", "No id appears twice", r"^duplicate key$"),
    (
        "consistency",
        "Consistency",
        "Retailers, stores and products named in one file exist in the other",
        r"not found in|of another retailer",
    ),
    (
        "timeliness",
        "Timeliness",
        "Nothing is dated after the dataset's own date, and periods are whole months",
        r"as_of_date|day of|not after period_end|not a Monday",
    ),
    (
        "validity",
        "Validity",
        "Ids, dates, numbers and value lists follow data/SCHEMA.md",
        r".",
    ),
)
ORDER = (
    "layout",
    "completeness",
    "validity",
    "uniqueness",
    "consistency",
    "timeliness",
    "documents",
    "volume",
)


def _check(
    ident: str, title: str, what: str, state: str, detail: str, **more: Any
) -> dict[str, Any]:
    return {
        "id": ident, "title": title, "what": what, "state": state, "detail": detail,
        "examples": more.get("examples", []),
    }  # fmt: skip


def _run(block: str, store: Store, settings: dict[str, Any]) -> Any:
    loaded = load_block(ROOT / "blocks", block).block
    ctx = make_context(store=store, settings=settings)
    return loaded.run(loaded.input_model(), ctx).output


def _rows(count: int) -> str:
    return f"{count:,} row" + ("" if count == 1 else "s")


def _row_checks(store: Store, rows_in: dict[str, int]) -> list[dict[str, Any]]:
    grouped = store.query(
        'SELECT "table" AS t, "column" AS c, problem AS p, count(DISTINCT row_id) AS n, '
        "min(row_id) AS example FROM clean.load_issues GROUP BY 1, 2, 3 ORDER BY n DESC, 1, 2, 3"
    )
    mine: dict[str, list[dict[str, Any]]] = {c[0]: [] for c in ROW_CHECKS}
    for g in grouped:
        for ident, _title, _what, pattern in ROW_CHECKS:
            if re.search(pattern, str(g["p"])):
                mine[ident].append(g)
                break
    out = []
    for ident, title, what, _pattern in ROW_CHECKS:
        found = mine[ident]
        if not found:
            out.append(_check(ident, title, what, "pass", "No problems found"))
            continue
        # A row with two problems of one kind is counted under the bigger one, so this is never overstated
        worst: dict[str, int] = {}
        for g in found:
            worst[g["t"]] = max(worst.get(g["t"], 0), int(g["n"]))
        blocking = any(
            n > MAX_LOST_SHARE * rows_in.get(t, 0)
            for t, n in worst.items()
            if t not in SUPPORTING
        )
        out.append(
            _check(
                ident, title, what, "fail" if blocking else "warn",
                "; ".join(f"{t}: {_rows(n)}" for t, n in worst.items()),
                examples=[
                    {"table": g["t"], "column": g["c"], "problem": g["p"],
                     "rows": int(g["n"]), "example": g["example"]}
                    for g in found[:EXAMPLES]
                ],
            )
        )  # fmt: skip
    return out


def _documents(store: Store) -> dict[str, Any]:
    title, what = (
        "Agreement files",
        "The terms can be read from each agreement and amendment",
    )
    read = _run("parse_agreement_terms", store, {})
    good, bad = len(read.terms), len(read.unparsed)
    if not bad:
        return _check(
            "documents", title, what, "pass", f"All {good:,} files can be read"
        )
    return _check(
        "documents", title, what, "warn",
        f"{bad:,} of {good + bad:,} files are worded in a way the patterns do not know. "
        "A model reads them in a run; with no model their deductions go to the analyst",
    )  # fmt: skip


def _volume(rows_in: dict[str, int]) -> dict[str, Any]:
    title, what = "Volume", "As many rows as the use case expects"
    low = [
        f"{t}: {rows_in.get(t, 0):,} of {n:,}"
        for t, n in MINIMUM.items()
        if rows_in.get(t, 0) < n
    ]
    if low:
        return _check(
            "volume", title, what, "warn", "Smaller than expected. " + "; ".join(low)
        )
    return _check(
        "volume", title, what, "pass",
        f"{rows_in['deductions']:,} deductions and {rows_in['visits']:,} store visits",
    )  # fmt: skip


def _not_run(after: str) -> list[dict[str, Any]]:
    titles = [(c[0], c[1], c[2]) for c in ROW_CHECKS] + [
        ("documents", "Agreement files", "The terms can be read from each file"),
        ("volume", "Volume", "As many rows as the use case expects"),
    ]
    return [_check(i, t, w, "skipped", after) for i, t, w in titles]


def _verdict(checks: list[dict[str, Any]], total: int, kept: int) -> dict[str, Any]:
    states = {c["state"] for c in checks}
    lost = total - kept
    named = ", ".join(c["title"].lower() for c in checks if c["state"] == "fail")
    if "fail" in states:
        status, title = "not_fit", "Not fit for this use case"
        text = f"Fix {named} in the files, then upload them again."
        if total and lost:
            text = (
                f"{lost:,} of {total:,} deductions would be left out of a run. " + text
            )
    elif "warn" in states:
        status, title = "review", "Can be used, with gaps"
        text = (
            f"A run checks {kept:,} of {total:,} deductions. The other {lost:,} are left out: "
            "they get no finding and do not reach the analyst queue."
            if lost
            else f"All {total:,} deductions would be checked. Look at the steps marked Review first."
        )
    else:
        status, title = "fit", "Fit for this use case"
        text = f"Every check passed. A run checks all {total:,} deductions."
    return {"status": status, "title": title, "text": text}


def _examine(folder: Path) -> dict[str, Any]:
    title, what = (
        "Files and layout",
        "Every file is there with its columns, and meta.json is complete",
    )
    total = kept = 0
    try:
        found = upload_data.check(folder)
    except (ValueError, OSError) as exc:
        checks = [_check("layout", title, what, "fail", str(exc))]
        checks += _not_run("Not checked: the files have to be complete first")
    else:
        checks = [
            _check(
                "layout", title, what, "pass",
                f"{len(found['csv'])} data files, {found['originals']:,} agreements, "
                f"{found['amendments']:,} amendments, as of {found['asOf']}",
            )
        ]  # fmt: skip
        store = Store()
        try:
            store.load_dir(folder)
            # required_tables is empty so that a folder with nothing usable is reported, not raised
            kept_rows = _run("load_tables", store, {"required_tables": []}).tables
            rows_in = {
                t: int(store.query(f"SELECT count(*) AS n FROM raw.{t}")[0]["n"])
                for t in kept_rows
            }
            total, kept = rows_in["deductions"], kept_rows["deductions"]
            checks += _row_checks(store, rows_in)
            checks += [_documents(store), _volume(rows_in)]
            if not kept and not any(c["state"] == "fail" for c in checks):
                checks[0] = _check(
                    "layout", title, what, "fail", "No deduction could be used"
                )
        except Exception as exc:  # whatever the files do to the reader is the finding
            reason = str(exc).splitlines()[0][:200] if str(exc) else type(exc).__name__
            checks = [
                _check("layout", title, what, "fail", f"Could not be read: {reason}"),
                *_not_run("Not checked: the files could not be read"),
            ]
            total = kept = 0
    checks.sort(key=lambda c: ORDER.index(c["id"]))
    return {
        "verdict": _verdict(checks, total, kept),
        "passed": sum(1 for c in checks if c["state"] == "pass"),
        "checks": checks,
        "deductions": {"total": total, "usable": kept},
        "checkedAt": int(dt.datetime.now(dt.UTC).timestamp() * 1000),
    }


def examine(folder: Path) -> dict[str, Any]:
    """Every check on one data folder, and the verdict."""
    with _ONE:
        return _examine(folder)
