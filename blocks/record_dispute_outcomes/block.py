"""record_dispute_outcomes: the run's outcomes ledger.

One row per deduction the run filed (status `filed`) or sent to the analyst (status
`queued`); deductions that are not disputed are not in it. The ledger is a table
(`kpi.dispute_ledger`, in every run) and a file in the outbox (`ledger.csv`, only in a
live run). An earlier status from the optional dispute history is carried over, because
whoever follows up, not this block, changes a status after filing. The one-line summary is
what the runner prints at the end of a demo.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict

from contract.block import Block, BlockContext, BlockResult

FindingValue = Literal[
    "valid", "invalid", "partial", "no_agreement", "insufficient_evidence"
]
ReasonValue = Literal[
    "duplicate", "outside_dates", "wrong_stores", "below_compliance", "over_fee", ""
]
RouteValue = Literal["auto_filed", "analyst", "none"]
LedgerStatus = Literal[
    "filed", "queued", "open", "won", "lost", "written_off", "withdrawn"
]
LEDGER_FILE = "ledger.csv"
STATUSES: tuple[LedgerStatus, ...] = (
    "filed",
    "queued",
    "open",
    "won",
    "lost",
    "written_off",
    "withdrawn",
)


class DeductionRecord(BaseModel):
    """The fields of DeductionRecord the ledger reads; others are ignored."""

    deduction_id: str
    retailer_id: str
    month: str
    agreement_ids: list[str]
    finding: FindingValue
    reason: ReasonValue
    disputable_amount: float
    route: RouteValue


class FiledDispute(BaseModel):
    deduction_id: str
    retailer_id: str
    amount: float
    pack_file: str
    idempotency_key: str


class LedgerRow(BaseModel):
    deduction_id: str
    retailer_id: str
    month: str
    agreement_ids: list[str]
    finding: FindingValue
    reason: ReasonValue
    amount: float
    route: RouteValue
    status: LedgerStatus
    as_of_date: dt.date


class RecordDisputeOutcomesInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    records: list[DeductionRecord]
    filed: list[FiledDispute]


class RecordDisputeOutcomesOutput(BaseModel):
    ledger: list[LedgerRow]
    summary: str = ""


class RecordDisputeOutcomesSettings(BaseModel):
    history_table: str = "raw.dispute_history"


def ledger_csv(rows: list[LedgerRow]) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(
        [
            "deduction_id",
            "retailer_id",
            "month",
            "agreement_ids",
            "finding",
            "reason",
            "amount",
            "route",
            "status",
            "as_of_date",
        ]
    )
    for r in rows:
        writer.writerow(
            [
                r.deduction_id,
                r.retailer_id,
                r.month,
                "|".join(r.agreement_ids),
                r.finding,
                r.reason,
                f"{r.amount:.2f}",
                r.route,
                r.status,
                r.as_of_date.isoformat(),
            ]
        )
    return out.getvalue()


class RecordDisputeOutcomes(
    Block[RecordDisputeOutcomesInput, RecordDisputeOutcomesOutput]
):
    name = "record_dispute_outcomes"
    input_model = RecordDisputeOutcomesInput
    output_model = RecordDisputeOutcomesOutput
    settings_model = RecordDisputeOutcomesSettings

    def run(
        self, inputs: RecordDisputeOutcomesInput, ctx: BlockContext
    ) -> BlockResult[RecordDisputeOutcomesOutput]:
        settings = RecordDisputeOutcomesSettings.model_validate(ctx.settings)
        as_of = dt.date.fromisoformat(
            str(ctx.store.meta.get("as_of_date", dt.date.today()))
        )
        history: dict[str, LedgerStatus] = {}
        if settings.history_table in ctx.store.tables():
            for h in ctx.store.query(
                f"SELECT deduction_id, status FROM {settings.history_table}"
            ):
                for known in STATUSES:
                    if known == str(h["status"]):
                        history[str(h["deduction_id"])] = known
        rows: list[LedgerRow] = []
        for r in sorted(inputs.records, key=lambda x: x.deduction_id):
            if r.route == "none":
                continue
            status: LedgerStatus = history.get(
                r.deduction_id, "filed" if r.route == "auto_filed" else "queued"
            )
            rows.append(
                LedgerRow(
                    deduction_id=r.deduction_id,
                    retailer_id=r.retailer_id,
                    month=r.month,
                    agreement_ids=r.agreement_ids,
                    finding=r.finding,
                    reason=r.reason,
                    amount=r.disputable_amount,
                    route=r.route,
                    status=status,
                    as_of_date=as_of,
                )
            )
        if rows:
            ctx.store.write("kpi.dispute_ledger", rows)
        else:
            ctx.store.write_query(
                "kpi.dispute_ledger",
                "SELECT CAST(NULL AS VARCHAR) AS deduction_id WHERE false",
            )
        if ctx.outbox is not None:
            ctx.outbox.write(LEDGER_FILE, ledger_csv(rows))  # only planned in a dry run
        by_status: dict[str, Decimal] = {}
        counts: dict[str, int] = {}
        for row in rows:
            counts[row.status] = counts.get(row.status, 0) + 1
            by_status[row.status] = by_status.get(row.status, Decimal(0)) + Decimal(
                str(row.amount)
            )
        parts = [
            f"{counts[s]} {s} ({by_status[s]:,.2f})" for s in STATUSES if s in counts
        ]
        not_disputed = sum(1 for r in inputs.records if r.route == "none")
        summary = (
            "Ledger: "
            + (", ".join(parts) if parts else "no disputes")
            + f"; {not_disputed} deductions not disputed"
            + f"; {len(inputs.filed)} packs written this run"
        )
        ctx.note(summary)
        return ctx.result(RecordDisputeOutcomesOutput(ledger=rows, summary=summary))
