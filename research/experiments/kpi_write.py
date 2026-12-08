"""T4 fix, measured: the compliance KPI step with the row-by-row write and with the bulk write.

The trace of a seed-42 run showed `compute_compliance_kpis` taking about three quarters of
the run. Inside it, `Store.write` inserts rows one at a time from Python (about a millisecond
a row), for the store-month, agreement-month and scope tables. The fix builds the same tables
from one VALUES query inside DuckDB. This script runs the step both ways on the same inputs,
checks that every table it writes is identical (rows and column types), and prints the
seconds.

    python -m research.experiments.kpi_write --data-dir data/out
"""

from __future__ import annotations

import argparse
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from blocks.classify_rep_notes.block import ClassifyRepNotes, ClassifyRepNotesInput
from blocks.compute_compliance_kpis.block import (
    ComputeComplianceKpis,
    ComputeComplianceKpisInput,
)
from blocks.consolidate_amendments.block import (
    ConsolidateAmendments,
    ConsolidateAmendmentsInput,
)
from blocks.load_tables.block import LoadTables, LoadTablesInput
from blocks.parse_agreement_terms.block import (
    ParseAgreementTerms,
    ParseAgreementTermsInput,
)
from contract.block import make_context
from contract.store import Store

ROOT = Path(__file__).resolve().parents[2]
TABLES = (
    "kpi.store_month_compliance",
    "kpi.agreement_month_compliance",
    "kpi.agreement_scope",
    "kpi.promo_sales_lift",
)


@dataclass
class Timing:
    label: str
    seconds: float
    rows: dict[str, int]
    tables: dict[str, list[dict[str, Any]]]
    types: dict[str, list[tuple[str, str]]]


def prepare(data_dir: Path) -> tuple[Store, ComputeComplianceKpisInput]:
    store = Store()
    store.load_dir(data_dir)

    def run(block: Any, inputs: Any) -> Any:
        return block().run(inputs, make_context(store=store)).output.model_dump()

    run(LoadTables, LoadTablesInput())
    parsed = run(ParseAgreementTerms, ParseAgreementTermsInput())
    agreements = run(
        ConsolidateAmendments, ConsolidateAmendmentsInput(terms=parsed["terms"])
    )
    flags = run(ClassifyRepNotes, ClassifyRepNotesInput())["note_flags"]
    return store, ComputeComplianceKpisInput(
        agreements=agreements["agreements"], note_flags=flags
    )


def measure(data_dir: Path, *, bulk: bool) -> Timing:
    store, inputs = prepare(data_dir)
    ctx = make_context(store=store, settings={"bulk_write": bulk})
    started = time.perf_counter()
    out = ComputeComplianceKpis().run(inputs, ctx).output
    seconds = time.perf_counter() - started
    tables: dict[str, list[dict[str, Any]]] = {}
    types: dict[str, list[tuple[str, str]]] = {}
    for t in TABLES:
        tables[t] = store.query(f"SELECT * FROM {t} ORDER BY ALL")
        types[t] = [
            (str(r["column_name"]), str(r["column_type"]))
            for r in store.query(f"DESCRIBE {t}")
        ]
    return Timing(
        "bulk write" if bulk else "row by row",
        seconds,
        {k: int(v) for k, v in out.tables.items()},
        tables,
        types,
    )


def identical(a: Timing, b: Timing) -> bool:
    return a.tables == b.tables and a.types == b.types and a.rows == b.rows


def format_report(before: Timing, after: Timing) -> list[str]:
    same = identical(before, after)
    speedup = before.seconds / after.seconds if after.seconds else 0.0
    return [
        "| compute_compliance_kpis | Seconds | Rows written |",
        "|---|---|---|",
        f"| before: {before.label} | {before.seconds:.2f} | {sum(before.rows.values())} |",
        f"| after: {after.label} | {after.seconds:.2f} | {sum(after.rows.values())} |",
        "",
        f"{speedup:.1f}x faster. Every table the step writes is "
        f"{'identical' if same else 'DIFFERENT'} (rows and column types).",
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data" / "out")
    args = parser.parse_args()
    data_dir = args.data_dir.resolve()
    before = measure(data_dir, bulk=False)
    after = measure(data_dir, bulk=True)
    print("\n".join(format_report(before, after)))


if __name__ == "__main__":
    main()
