"""file_disputes: write one evidence pack per automatic filing and the analyst queue.

Nothing leaves the machine: packs and the queue are files in the outbox, and a dry run
only records that they would be written. A valid deduction is never filed, checked again
here as a second line of defence. A file is named from the deduction id, so a re-run
overwrites it instead of adding a second filing. An optional dispute history (earlier
runs) stops a deduction being filed or queued twice.
"""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import io
from typing import Any, Literal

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
TermName = Literal[
    "retailer_id",
    "stores",
    "cluster",
    "products",
    "mechanic",
    "start",
    "end",
    "monthly_fee",
    "threshold_pct",
    "shelf_share_pct",
    "promo_code",
]
FILEABLE = ("invalid", "partial")
CLOSED = {"filed", "won", "lost", "withdrawn", "written_off"}
QUEUE_FILE = "analyst_queue.csv"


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


class EffectiveTerms(BaseModel):
    """The fields of EffectiveTerms an evidence pack shows; others are ignored."""

    agreement_id: str
    promo_code: str
    start: dt.date
    end: dt.date
    monthly_fee: float
    threshold_pct: float
    source_file: dict[TermName, str]
    amendments: list[str] = Field(default_factory=list)


class FiledDispute(BaseModel):
    deduction_id: str
    retailer_id: str
    amount: float
    pack_file: str
    idempotency_key: str


class FileDisputesInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    records: list[DeductionRecord]
    agreements: list[EffectiveTerms]


class FileDisputesOutput(BaseModel):
    filed: list[FiledDispute]
    queued: int = 0
    already_handled: int = 0
    summary: str = ""


class FileDisputesSettings(BaseModel):
    history_table: str = "raw.dispute_history"


def idempotency_key(r: DeductionRecord) -> str:
    text = f"{r.deduction_id}|{r.finding}|{r.reason}|{r.disputable_amount:.2f}"
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def pack_name(deduction_id: str) -> str:
    return f"dispute_{deduction_id}.md"


def pack_text(
    r: DeductionRecord,
    ded: dict[str, Any],
    terms: dict[str, EffectiveTerms],
    key: str,
) -> str:
    lines = [
        f"# Dispute pack for deduction {r.deduction_id}",
        "",
        f"Idempotency key: `{key}`",
        "",
        "## The deduction",
        f"- Retailer: {r.retailer_id}",
        f"- Invoice: {ded.get('invoice_id', '')}",
        f"- Taken on: {ded.get('date', r.date)}",
        f"- Promotion period: {ded.get('period_start', '')} to {ded.get('period_end', '')}",
        f"- Amount deducted: {ded.get('amount', '')}",
        f"- Stores cited: {ded.get('stores_cited', '')}",
        f"- Reference: {ded.get('reference_text', '')}",
        "",
        "## Our finding",
        f"- Finding: {r.finding} ({r.reason})",
        f"- Amount we dispute: {r.disputable_amount:.2f}",
        f"- Calculation: {r.calculation or 'n/a'}",
        f"- Agreement file that decided: {r.deciding_file or 'n/a'}",
        "",
        "## Agreements",
    ]
    for aid in r.agreement_ids:
        t = terms.get(aid)
        if t is None:
            lines.append(f"- {aid}")
            continue
        files = ", ".join(sorted(set(t.source_file.values()) | {aid}))
        lines.append(
            f"- {aid}: code {t.promo_code}, {t.start} to {t.end}, fee {t.monthly_fee:.2f}"
            f" a month, threshold {t.threshold_pct:g}% (files: {files})"
        )
    lines += ["", "## Evidence"]
    for e in r.evidence:
        quote = f': "{e.quote}"' if e.quote else ""
        lines.append(f"- {e.source} {e.id}{quote}")
    return "\n".join(lines) + "\n"


def queue_csv(items: list[tuple[DeductionRecord, int]]) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(
        [
            "deduction_id",
            "retailer_id",
            "month",
            "finding",
            "reason",
            "amount",
            "exception",
            "age_days",
            "agreement_ids",
        ]
    )
    for r, age in items:
        writer.writerow(
            [
                r.deduction_id,
                r.retailer_id,
                r.month,
                r.finding,
                r.reason,
                f"{r.disputable_amount:.2f}",
                r.exception or "",
                age,
                "|".join(r.agreement_ids),
            ]
        )
    return out.getvalue()


class FileDisputes(Block[FileDisputesInput, FileDisputesOutput]):
    name = "file_disputes"
    input_model = FileDisputesInput
    output_model = FileDisputesOutput
    settings_model = FileDisputesSettings

    def run(
        self, inputs: FileDisputesInput, ctx: BlockContext
    ) -> BlockResult[FileDisputesOutput]:
        settings = FileDisputesSettings.model_validate(ctx.settings)
        terms = {a.agreement_id: a for a in inputs.agreements}
        deductions = {
            str(r["deduction_id"]): r
            for r in ctx.store.query("SELECT * FROM clean.deductions")
        }
        history: dict[str, str] = {}
        if settings.history_table in ctx.store.tables():
            history = {
                str(r["deduction_id"]): str(r["status"])
                for r in ctx.store.query(
                    f"SELECT deduction_id, status FROM {settings.history_table}"
                )
            }
        as_of = dt.date.fromisoformat(
            str(ctx.store.meta.get("as_of_date", dt.date.today()))
        )
        filed: list[FiledDispute] = []
        queue: list[tuple[DeductionRecord, int]] = []
        handled = 0
        for r in sorted(inputs.records, key=lambda x: x.deduction_id):
            if r.route == "none":
                continue
            if history.get(r.deduction_id) in CLOSED:
                handled += 1
                continue
            if r.route == "analyst":
                queue.append((r, (as_of - r.date).days))
                continue
            if r.finding not in FILEABLE or r.exception is not None:
                raise RuntimeError(
                    f"{r.deduction_id}: a {r.finding} deduction"
                    f"{' with an exception' if r.exception else ''} was routed to "
                    "auto_filed; refusing to file it"
                )
            key = idempotency_key(r)
            name = pack_name(r.deduction_id)
            ded = deductions.get(r.deduction_id, {})
            text = pack_text(r, ded, terms, key)
            if ctx.outbox is not None:
                ctx.outbox.write(name, text)
            filed.append(
                FiledDispute(
                    deduction_id=r.deduction_id,
                    retailer_id=r.retailer_id,
                    amount=r.disputable_amount,
                    pack_file=name,
                    idempotency_key=key,
                )
            )
            ctx.decide(
                r.deduction_id, "filed", f"{r.reason}: {r.disputable_amount:.2f}"
            )
        if ctx.outbox is not None:
            ctx.outbox.write(QUEUE_FILE, queue_csv(queue))
        summary = (
            f"{len(filed)} disputes filed, {len(queue)} cases queued for the analyst, "
            f"{handled} already handled"
        )
        ctx.note(summary)
        return ctx.result(
            FileDisputesOutput(
                filed=filed, queued=len(queue), already_handled=handled, summary=summary
            )
        )
