"""record_dispute_rollback: a way back for every filing.

One row per filed dispute with the action that reverses it (withdraw the dispute) and the
same idempotency key as the filing, written to the outbox as rollback.csv. In a dry run
the rows are returned but the file is only planned, so nothing is written.
"""

from __future__ import annotations

import csv
import io
from typing import Literal

from pydantic import BaseModel, ConfigDict

from contract.block import Block, BlockContext, BlockResult

ROLLBACK_FILE = "rollback.csv"


class FiledDispute(BaseModel):
    deduction_id: str
    retailer_id: str
    amount: float
    pack_file: str
    idempotency_key: str


class RollbackRow(BaseModel):
    deduction_id: str
    pack_file: str
    reverse_action: Literal["withdraw_dispute"] = "withdraw_dispute"
    idempotency_key: str


class RecordDisputeRollbackInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filed: list[FiledDispute]


class RecordDisputeRollbackOutput(BaseModel):
    rollback: list[RollbackRow]
    summary: str = ""


class RecordDisputeRollbackSettings(BaseModel):
    pass


def rollback_csv(rows: list[RollbackRow]) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["deduction_id", "pack_file", "reverse_action", "idempotency_key"])
    for r in rows:
        writer.writerow(
            [r.deduction_id, r.pack_file, r.reverse_action, r.idempotency_key]
        )
    return out.getvalue()


class RecordDisputeRollback(
    Block[RecordDisputeRollbackInput, RecordDisputeRollbackOutput]
):
    name = "record_dispute_rollback"
    input_model = RecordDisputeRollbackInput
    output_model = RecordDisputeRollbackOutput
    settings_model = RecordDisputeRollbackSettings

    def run(
        self, inputs: RecordDisputeRollbackInput, ctx: BlockContext
    ) -> BlockResult[RecordDisputeRollbackOutput]:
        rows = [
            RollbackRow(
                deduction_id=f.deduction_id,
                pack_file=f.pack_file,
                idempotency_key=f.idempotency_key,
            )
            for f in sorted(inputs.filed, key=lambda x: x.deduction_id)
        ]
        if ctx.outbox is not None:
            ctx.outbox.write(ROLLBACK_FILE, rollback_csv(rows))
        summary = (
            f"{len(rows)} rollback rows, each reversible by withdrawing the dispute"
        )
        ctx.note(summary)
        return ctx.result(RecordDisputeRollbackOutput(rollback=rows, summary=summary))
