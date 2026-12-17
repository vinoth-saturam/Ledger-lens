"""Data quality at the two ends of a run, and a verdict for each.

`examine`: is this dataset fit for the use case? First the files a run cannot do without, then their names, copies and
format, then their rows. `finished`: do the tables a run built hold together, before a report reads them?

The row checks of `examine` are the ones a run makes: the `load_tables` block is run on the folder, and what it would keep out is
sorted into the usual quality dimensions. So the verdict never disagrees with what the run does. Nothing is changed
in the folder, no model is called, and the answer key is never read (the store refuses to).
"""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import re
from collections.abc import Callable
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
    "required",
    "names",
    "duplicates",
    "format",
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


FILE_CHECKS = (
    ("required", "Required files", "The files a run cannot do without"),
    (
        "names",
        "File names",
        "Names follow data/SCHEMA.md: deductions.csv, A001.md, A001_amend_1.md, with no gaps",
    ),
    ("duplicates", "Duplicate files", "No file is a copy of another"),
    (
        "format",
        "File format",
        "UTF-8 text, every column present, every row as wide as its header, and meta.json complete",
    ),
)
LATER = (
    ("documents", "Agreement files", "The terms can be read from each file"),
    ("volume", "Volume", "As many rows as the use case expects"),
)


def _issue(file: str, where: str, problem: str, rows: int = 1) -> dict[str, Any]:
    return {
        "table": file, "column": where, "problem": problem, "rows": rows, "example": "",
    }  # fmt: skip


def _from(ident: str, problems: list[dict[str, Any]], good: str, bad: str) -> Any:
    """One file check from what it found: `bad` is its state when it found something."""
    _, title, what = next(c for c in FILE_CHECKS if c[0] == ident)
    if not problems:
        return _check(ident, title, what, "pass", good)
    files = len({p["table"] for p in problems})
    first, where = problems[0]["problem"], problems[0]["table"]
    if where not in first and where not in ("dataset", "agreements/*.md"):
        first = f"{where}: {first}"
    return _check(
        ident, title, what, bad,
        first if len(problems) == 1 else f"{files:,} file" + ("s" if files > 1 else "") + " to look at",
        examples=problems[:EXAMPLES],
    )  # fmt: skip


def _read_csv(path: Path) -> tuple[int, int, str]:
    """(rows, rows that are not as wide as the header, what stops it from being read or "")."""
    rows = ragged = 0
    try:
        with path.open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.reader(handle)
            width = len(next(reader, []))
            for row in reader:
                if row:
                    rows += 1
                    ragged += len(row) != width
    except UnicodeError:
        return rows, ragged, "is not UTF-8 text"
    except csv.Error as exc:
        return rows, ragged, f"is not a CSV file ({exc})"
    return rows, ragged, ""


def _misnamed(folder: Path) -> list[dict[str, Any]]:
    """Files a run passes over, or reads as something else, because of their name."""
    wanted = [*upload_data.required_csv(), "meta.json"]
    found = []
    for path in sorted(folder.iterdir()):
        if not path.is_file() or path.name in wanted:
            continue
        if re.fullmatch(r"(?i)a\d+.*\.md", path.name):
            found.append(
                _issue(path.name, "folder", "belongs in the agreements folder")
            )
            continue
        plain = re.sub(r"[^a-z]", "", path.stem.lower())
        near = next(
            (
                w
                for w in wanted
                if plain.startswith(re.sub(r"[^a-z]", "", Path(w).stem))
            ),
            None,
        )
        if near:
            found.append(
                _issue(path.name, "file name", f"not read by a run; meant as {near}?")
            )
    docs = folder / "agreements"
    for path in sorted(docs.iterdir()) if docs.is_dir() else []:
        if path.is_file() and not upload_data.AGREEMENT.fullmatch(
            f"agreements/{path.name}"
        ):
            found.append(
                _issue(
                    f"agreements/{path.name}", "file name",
                    "not named like A001.md or A001_amend_1.md",
                )
            )  # fmt: skip
    return found


def _copies(folder: Path) -> list[dict[str, Any]]:
    """Files with the same content. Only files of the same size are read."""
    wanted = upload_data.required_csv()
    sizes: dict[int, list[Path]] = {}
    for path in [*folder.glob("*.*"), *(folder / "agreements").glob("*.*")]:
        if path.is_file():
            sizes.setdefault(path.stat().st_size, []).append(path)
    seen: dict[str, str] = {}
    found = []
    for paths in sizes.values():
        if len(paths) < 2:
            continue
        # The file a run reads is the original, whatever the copy is called
        for path in sorted(paths, key=lambda p: (p.name not in wanted, p.as_posix())):
            name = path.relative_to(folder).as_posix()
            mark = hashlib.sha256(path.read_bytes()).hexdigest()
            if mark in seen:
                found.append(_issue(name, "content", f"the same as {seen[mark]}"))
            else:
                seen[mark] = name
    return found


def _file_checks(folder: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The four checks on the files themselves, and the required files one by one."""
    files: list[dict[str, Any]] = []
    broken: list[dict[str, Any]] = []
    for name in upload_data.required_csv():
        if not (folder / name).is_file():
            files.append({"name": name, "ok": False, "detail": "Missing"})
            continue
        rows, ragged, wrong = _read_csv(folder / name)
        files.append({"name": name, "ok": True, "detail": _rows(rows)})
        if wrong:
            broken.append(_issue(name, "file", wrong))
            continue
        try:
            upload_data.check_header(folder, name)
        except ValueError as exc:
            broken.append(_issue(name, "header", str(exc)))
        if ragged:
            broken.append(
                _issue(name, "cells", "more or fewer cells than the header", ragged)
            )
    as_of = ""
    if (folder / "meta.json").is_file():
        try:
            as_of = upload_data.check_meta(folder)
        except ValueError as exc:
            broken.append(_issue("meta.json", "settings", str(exc)))
    files.append(
        {"name": "meta.json", "ok": (folder / "meta.json").is_file(),
         "detail": f"as of {as_of}" if as_of else "Incomplete" if (folder / "meta.json").is_file() else "Missing"}
    )  # fmt: skip
    originals, amendments = upload_data.documents(folder)
    enough = len(originals) >= upload_data.MIN_AGREEMENTS
    files.append(
        {"name": "agreements/*.md", "ok": enough,
         "detail": f"{len(originals):,} originals, {len(amendments):,} amendments"
         + ("" if enough else f"; at least {upload_data.MIN_AGREEMENTS} originals needed")}
    )  # fmt: skip
    missing = [
        _issue(f["name"], "file", f"{f['name']}: {f['detail'].lower()}")
        for f in files
        if not f["ok"]
    ]
    names = _misnamed(folder)
    try:
        upload_data.check_names(folder)
        numbered = True
    except ValueError as exc:
        names.insert(0, _issue("agreements/*.md", "numbering", str(exc)))
        numbered = False
    return [
        _from("required", missing, f"All {len(files)} are there", "fail"),
        _from("names", names, "Every file is named as a run expects", "warn" if numbered else "fail"),
        _from("duplicates", _copies(folder), "No two files are the same", "warn"),
        _from("format", broken, "The files that are there can be read" if missing else "Every file can be read", "fail"),
    ], files  # fmt: skip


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
    titles = [(c[0], c[1], c[2]) for c in ROW_CHECKS] + list(LATER)
    return [_check(i, t, w, "skipped", after) for i, t, w in titles]


def _ordered(checks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(checks, key=lambda c: ORDER.index(c["id"]))


def plan() -> dict[str, Any]:
    """What will be checked, for a dataset nobody has checked yet."""
    names = [*upload_data.required_csv(), "meta.json", "agreements/*.md"]
    return {
        "files": [{"name": n, "ok": False, "detail": ""} for n in names],
        "checks": _ordered(
            [_check(i, t, w, "skipped", "") for i, t, w in FILE_CHECKS] + _not_run("")
        ),
    }


def _verdict(checks: list[dict[str, Any]], total: int, kept: int) -> dict[str, Any]:
    states = {c["state"] for c in checks}
    lost = total - kept
    named = ", ".join(c["title"].lower() for c in checks if c["state"] == "fail")
    if "fail" in states:
        status, title = "not_fit", "Not fit for this use case"
        short = next((c for c in checks if c["id"] == "required"), None)
        text = (
            "A run needs every required file. Add the missing ones, then upload them again."
            if short and short["state"] == "fail"
            else f"Fix {named} in the files, then upload them again."
        )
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
    checks, files = _file_checks(folder)
    total = kept = 0
    stopped = [c["title"].lower() for c in checks if c["id"] in ("required", "format") and c["state"] == "fail"]  # fmt: skip
    if stopped:
        checks += _not_run(f"Not checked: fix the {' and the '.join(stopped)} first")
    else:
        store = Store()
        try:
            store.load_dir(folder)
            # required_tables is empty so that a folder with nothing usable is reported, not raised
            kept_rows = _run("load_tables", store, {"required_tables": []}).tables
            rows_in = {
                t: int(store.query(f"SELECT count(*) AS n FROM raw.{t}")[0]["n"])
                for t in kept_rows
            }
            rows = [*_row_checks(store, rows_in), _documents(store), _volume(rows_in)]
            total, kept = rows_in["deductions"], kept_rows["deductions"]
            if not kept and not any(c["state"] == "fail" for c in rows):
                volume = rows[-1]
                volume["state"], volume["detail"] = "fail", "No deduction could be used"
            checks += rows
        except Exception as exc:  # whatever the files do to the reader is the finding
            reason = str(exc).splitlines()[0][:200] if str(exc) else type(exc).__name__
            problem = _issue("dataset", "file", f"Could not be read: {reason}")
            checks[3] = _from("format", [problem], "", "fail")
            checks += _not_run("Not checked: the files could not be read")
    checks = _ordered(checks)
    return {
        "verdict": _verdict(checks, total, kept),
        "passed": sum(1 for c in checks if c["state"] == "pass"),
        "files": files,
        "checks": checks,
        "deductions": {"total": total, "usable": kept},
        "checkedAt": int(dt.datetime.now(dt.UTC).timestamp() * 1000),
    }


def examine(folder: Path) -> dict[str, Any]:
    """Every check on one data folder, and the verdict."""
    with _ONE:
        return _examine(folder)


# --- the tables a run built -----------------------------------------------------------

Query = Callable[[str], list[dict[str, Any]]]
# A KPI table no report can do without: empty, it is a failure and not just a quiet month
CORE_KPI = ("store_month_compliance", "agreement_month_compliance", "dispute_ledger")
# id column -> the clean table that has to know it
KNOWN = {
    "deduction_id": "deductions",
    "store_id": "stores",
    "retailer_id": "retailers",
    "product_id": "products",
}


def finished(
    query: Query, tables: list[dict[str, Any]], limit: float | None
) -> dict[str, Any]:
    """Checks on the raw, clean and KPI tables of the last run, read from the warehouse, before a report uses them."""
    rows = {f"{t['layer']}.{t['table']}": int(t["rows"]) for t in tables}
    columns = {
        f"{t['layer']}.{t['table']}": {c["name"] for c in t["columns"]} for t in tables
    }
    kpi = [t for t in rows if t.startswith("kpi.")]
    checks: list[dict[str, Any]] = []

    def add(
        ident: str, title: str, what: str, ready: bool, found: list[dict[str, Any]], good: str, bad: str,
    ) -> None:  # fmt: skip
        if not ready:
            checks.append(
                _check(ident, title, what, "skipped", "The run did not build these tables")
            )  # fmt: skip
        elif found:
            detail = "; ".join(f"{f['table']}: {f['problem']}" for f in found[:3])
            checks.append(_check(ident, title, what, bad, detail, examples=found[:EXAMPLES]))  # fmt: skip
        else:
            checks.append(_check(ident, title, what, "pass", good))

    def count(sql: str) -> int:
        return int(query(sql)[0]["n"] or 0)

    pairs = [
        (f"raw.{t.removeprefix('clean.')}", t)
        for t in rows
        if t.startswith("clean.") and "raw." + t.removeprefix("clean.") in rows
    ]
    left = [
        _issue(clean, "rows", f"{_rows(rows[raw] - rows[clean])} of {rows[raw]:,} left out", rows[raw] - rows[clean])
        for raw, clean in pairs
        if rows[raw] > rows[clean]
    ]  # fmt: skip
    add(
        "carried", "Nothing lost on the way", "Every raw row reached its clean table",
        bool(pairs), left,
        f"{sum(rows[c] for _, c in pairs):,} rows in {len(pairs)} tables, none left out", "warn",
    )  # fmt: skip
    core = [f"kpi.{t}" for t in CORE_KPI if f"kpi.{t}" in rows]
    empty = [_issue(t, "rows", "is empty") for t in core if not rows[t]]
    add(
        "filled", "KPI tables are filled", "The tables every report rests on have rows",
        bool(core), empty,
        ", ".join(f"{t.removeprefix('kpi.')}: {rows[t]:,}" for t in core), "fail",
    )  # fmt: skip
    unknown = []
    for table in kpi:
        for column, owner in KNOWN.items():
            if column not in columns[table] or f"clean.{owner}" not in rows:
                continue
            n = count(
                f"select count(*) as n from {table} k where not exists "
                f"(select 1 from clean.{owner} c where c.{column} = k.{column})"
            )
            if n:
                unknown.append(
                    _issue(table, column, f"{_rows(n)} not found in clean.{owner}", n)
                )
    add(
        "linked", "Every KPI row links back", "Each id in a KPI table exists in its clean table",
        bool(kpi), unknown, f"{len(kpi)} KPI tables checked", "fail",
    )  # fmt: skip
    ranges = [
        ("kpi.agreement_month_compliance", "compliance_rate", "compliance_rate not between 0 and 1", "outside 0 to 1"),
        ("kpi.agreement_month_compliance", "stores_complying", "stores_complying > stores_visited", "more complying than visited stores"),
        ("kpi.dispute_ledger", "amount", "amount < 0", "below zero"),
        ("kpi.recovery_forecast", "expected_amount", "expected_amount < 0 or expected_amount > amount_deducted", "more than was deducted, or below zero"),
    ]  # fmt: skip
    ranges = [r for r in ranges if r[1] in columns.get(r[0], set())]
    odd = [
        _issue(table, column, f"{_rows(n)} {problem}", n)
        for table, column, where, problem in ranges
        if (n := count(f"select count(*) as n from {table} where {where}"))
    ]
    add(
        "ranges", "Figures are possible", "Rates are between 0 and 1, and no amount is below zero",
        bool(ranges), odd, f"{len(ranges)} measures checked", "fail",
    )  # fmt: skip
    ledger = "kpi.dispute_ledger" in rows and "clean.deductions" in rows
    wrong = []
    if ledger:
        rules = [
            ("more than the deduction itself", "l.amount > d.amount + 0.01"),
            ("filed without being invalid or partial", "l.route = 'auto_filed' and l.finding not in ('invalid', 'partial')"),
        ]  # fmt: skip
        if limit:
            rules.append(
                ("filed over the limit", f"l.route = 'auto_filed' and l.amount > {float(limit)}")
            )  # fmt: skip
        for problem, where in rules:
            n = count(
                "select count(*) as n from kpi.dispute_ledger l "
                f"join clean.deductions d on d.deduction_id = l.deduction_id where {where}"
            )
            if n:
                wrong.append(
                    _issue("kpi.dispute_ledger", "amount", f"{_rows(n)} {problem}", n)
                )
    add(
        "ledger", "The ledger keeps the rules",
        "No dispute is more than its deduction, and nothing is filed over the limit or without a finding",
        ledger, wrong, f"{_rows(rows.get('kpi.dispute_ledger', 0))} checked", "fail",
    )  # fmt: skip
    return {"checks": checks, "passed": sum(1 for c in checks if c["state"] == "pass")}
