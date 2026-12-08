"""cap_filings_per_run: never file more than N disputes in one run.

A hard limit for unattended writes. With a cap set, the oldest automatic filings are kept
and the newest are held: they go to the analyst with the exception PER_RUN_CAP, keeping
their finding and amount. With no cap (the default, and always in an evaluation) nothing
changes.
"""

from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from contract.block import Block, BlockContext, BlockResult

FindingValue = Literal[
    "valid", "invalid", "partial", "no_agreement", "insufficient_evidence"
]
ReasonValue = Literal[
    "duplicate", "outside_dates", "wrong_stores", "below_compliance", "over_fee", ""
]
RouteValue = Literal["auto_filed", "analyst", "none"]
EvidenceSource = Literal["deductions", "visits", "stores", "agreements"]
ExceptionReason = Literal[
    "NO_AGREEMENT",
    "INSUFFICIENT_EVIDENCE",
    "MATCH_UNCLEAR",
    "TERMS_NEEDS_REVIEW",
    "AGENT_CAP",
    "AGENT_UNDECIDED",
    "MODEL_ERROR",
    "EVIDENCE_CHECK_FAILED",
    "OVER_LIMIT",
    "PER_RUN_CAP",
]
DecidedBy = Literal["rules", "agent", "fallback"]


class Evidence(BaseModel):
    source: EvidenceSource
    id: str
    quote: str | None = None


class DeductionRecord(BaseModel):
    deduction_id: str
    retailer_id: str
    month: str
    date: dt.date
    agreement_ids: list[str]
    finding: FindingValue
    reason: ReasonValue
    disputable_amount: float
    route: RouteValue
    evidence: list[Evidence]
    exception: ExceptionReason | None = None
    decided_by: DecidedBy = "rules"
    deciding_file: str | None = None
    calculation: str = ""


class CapFilingsPerRunInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    records: list[DeductionRecord]


class CapFilingsPerRunOutput(BaseModel):
    records: list[DeductionRecord]
    held: int = 0
    summary: str = ""


class CapFilingsPerRunSettings(BaseModel):
    cap: int | None = Field(default=None, ge=0)


class CapFilingsPerRun(Block[CapFilingsPerRunInput, CapFilingsPerRunOutput]):
    name = "cap_filings_per_run"
    input_model = CapFilingsPerRunInput
    output_model = CapFilingsPerRunOutput
    settings_model = CapFilingsPerRunSettings

    def run(
        self, inputs: CapFilingsPerRunInput, ctx: BlockContext
    ) -> BlockResult[CapFilingsPerRunOutput]:
        settings = CapFilingsPerRunSettings.model_validate(ctx.settings)
        filing = [r for r in inputs.records if r.route == "auto_filed"]
        held_ids: set[str] = set()
        if settings.cap is not None and len(filing) > settings.cap:
            oldest_first = sorted(filing, key=lambda r: (r.date, r.deduction_id))
            held_ids = {r.deduction_id for r in oldest_first[settings.cap :]}
        records: list[DeductionRecord] = []
        for r in inputs.records:
            if r.deduction_id in held_ids:
                r = r.model_copy(
                    update={"route": "analyst", "exception": "PER_RUN_CAP"}
                )
                ctx.decide(
                    r.deduction_id, "held", f"per-run cap of {settings.cap} reached"
                )
            records.append(r)
        cap_text = "off" if settings.cap is None else str(settings.cap)
        summary = f"cap {cap_text}: {len(filing) - len(held_ids)} of {len(filing)} filings kept, {len(held_ids)} held"
        ctx.note(summary)
        return ctx.result(
            CapFilingsPerRunOutput(records=records, held=len(held_ids), summary=summary)
        )
