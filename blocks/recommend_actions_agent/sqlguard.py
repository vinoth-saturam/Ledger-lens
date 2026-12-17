"""Checks a KPI query before it runs, and runs it read-only.

The same file is copied into every block that runs a KPI query (blocks do not import each
other); tests/test_insight_blocks.py keeps the copies identical.

A KPI query is one SELECT over clean.* or kpi.* tables. It returns a `value` column (a
number) and, for a breakdown, a `label` column. Nothing else is allowed: no writes, no
files, no raw tables (raw is data as it arrived, never a business figure).
"""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Any

from contract.store import Store, StoreError

FORBIDDEN = re.compile(
    r"\b(insert|update|delete|drop|create|alter|attach|detach|copy|pragma|call|"
    r"install|load|export|import|truncate|grant|vacuum)\b",
    re.I,
)
FILES = re.compile(
    r"\b(read_\w+|glob|http\w*|scan_\w+|parquet_\w+|sniff_csv)\s*\(", re.I
)
TABLE_REF = re.compile(r"\b(raw|clean|kpi)\.([a-z_][a-z0-9_]*)\b", re.I)
MAX_ROWS = 200


def check_sql(sql: str, allowed: set[str]) -> list[str]:
    """What is wrong with this query, in words; empty when it may run."""
    text = sql.strip().rstrip(";").strip()
    problems: list[str] = []
    if not text:
        return ["the query is empty"]
    if ";" in text:
        problems.append("one statement only")
    if "--" in text or "/*" in text:
        problems.append("no comments in a KPI query")
    if text.split(None, 1)[0].lower() not in ("select", "with"):
        problems.append("it must start with SELECT or WITH")
    if FORBIDDEN.search(text):
        problems.append("it changes data or loads something; only reading is allowed")
    if FILES.search(text):
        problems.append("it reads a file or a URL; only the tables may be read")
    refs = {
        f"{m.group(1).lower()}.{m.group(2).lower()}" for m in TABLE_REF.finditer(text)
    }
    if not refs:
        problems.append("it reads no table; name one as clean.<table> or kpi.<table>")
    for ref in sorted(refs):
        if ref.startswith("raw."):
            problems.append(f"{ref} is raw data; use the clean table")
        elif ref not in allowed:
            problems.append(f"{ref} is not a table of this dataset")
    return problems


def number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int | float | Decimal):
        return float(value)
    return None


def run_sql(
    store: Store, sql: str, allowed: set[str], limit: int = MAX_ROWS
) -> tuple[list[dict[str, Any]], list[str]]:
    """The rows (at most `limit`) and the problems. A query that fails to run is a problem,
    never an exception, because a bad proposal must not stop the run."""
    problems = check_sql(sql, allowed)
    if problems:
        return [], problems
    text = sql.strip().rstrip(";").strip()
    try:
        rows = store.query(f"SELECT * FROM ({text}) AS q LIMIT {int(limit)}")
    except StoreError as exc:
        return [], [str(exc)]
    except Exception as exc:  # the database's own message says what is wrong
        return [], [" ".join(str(exc).split())[:300]]
    if rows and "value" not in rows[0]:
        return rows, ["the query must return a column called value"]
    if rows and any(
        number(r.get("value")) is None for r in rows if r["value"] is not None
    ):
        return rows, ["value must be a number"]
    if not rows:
        return rows, ["the query returned no rows"]
    return rows, []
