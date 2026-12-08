"""route_by_limits: which findings are filed with no one watching, and which go to a person.

A finding is `auto_filed` only when it is invalid or partial, its disputable amount is
within the filing limit, it carries no exception, and the rules (not a fallback) decided
it. A valid deduction is never filed. Anything the system could not decide, and anything
over the limit, goes to the analyst with its reason. The limit comes from meta.json
(`params.auto_file_limit_inr`), never from code.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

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
FILEABLE = ("invalid", "partial")


class Evidence(BaseModel):
    source: EvidenceSource
    id: str
    quote: str | None = None


class Finding(BaseModel):
    deduction_id: str
    agreement_ids: list[str]
    finding: FindingValue
    reason: ReasonValue
    disputable_amount: float
    evidence: list[Evidence]
    deciding_rule: int | None = None
    deciding_file: str | None = None
    calculation: str = ""
    decided_by: DecidedBy = "rules"
    unclear: bool = False
    unclear_why: str = ""
    exception: ExceptionReason | None = None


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


class RouteByLimitsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    findings: list[Finding]


class RouteByLimitsOutput(BaseModel):
    records: list[DeductionRecord]
    auto_filed: int = 0
    analyst: int = 0
    summary: str = ""


class RouteByLimitsSettings(BaseModel):
    limit_param: str = "auto_file_limit_inr"
    fallback_limit_inr: float | None = None
    hold_unclear: bool = True


def find_limit(ctx: BlockContext, settings: RouteByLimitsSettings) -> Decimal:
    params: Any = ctx.store.meta.get("params") or {}
    value = params.get(settings.limit_param, settings.fallback_limit_inr)
    if value is None:
        raise ValueError(
            f"no filing limit: meta.json has no params.{settings.limit_param} "
            "and no fallback_limit_inr is set"
        )
    return Decimal(str(value))


def route(
    f: Finding, limit: Decimal, settings: RouteByLimitsSettings
) -> tuple[RouteValue, ExceptionReason | None]:
    """The route for one finding, and the exception that explains an analyst route."""
    if f.exception is not None:
        return "analyst", f.exception
    if f.decided_by == "fallback":
        return "analyst", "MODEL_ERROR"
    if f.finding in FILEABLE:
        if settings.hold_unclear and f.unclear:
            return "analyst", "AGENT_UNDECIDED"
        if Decimal(str(f.disputable_amount)) > limit:
            return "analyst", "OVER_LIMIT"
        return "auto_filed", None
    if f.finding == "no_agreement":
        return "analyst", "NO_AGREEMENT"
    if f.finding == "insufficient_evidence":
        return "analyst", "INSUFFICIENT_EVIDENCE"
    return "none", None  # valid: never filed


class RouteByLimits(Block[RouteByLimitsInput, RouteByLimitsOutput]):
    name = "route_by_limits"
    input_model = RouteByLimitsInput
    output_model = RouteByLimitsOutput
    settings_model = RouteByLimitsSettings

    def run(
        self, inputs: RouteByLimitsInput, ctx: BlockContext
    ) -> BlockResult[RouteByLimitsOutput]:
        settings = RouteByLimitsSettings.model_validate(ctx.settings)
        limit = find_limit(ctx, settings)
        rows = {
            str(r["deduction_id"]): r
            for r in ctx.store.query(
                "SELECT deduction_id, retailer_id, date, period_start "
                "FROM clean.deductions"
            )
        }
        records: list[DeductionRecord] = []
        for f in sorted(inputs.findings, key=lambda x: x.deduction_id):
            row = rows.get(f.deduction_id)
            if row is None:
                raise ValueError(f"finding for {f.deduction_id}: no such deduction")
            where, exception = route(f, limit, settings)
            records.append(
                DeductionRecord(
                    deduction_id=f.deduction_id,
                    retailer_id=str(row["retailer_id"]),
                    month=str(row["period_start"])[:7],
                    date=row["date"],
                    agreement_ids=f.agreement_ids,
                    finding=f.finding,
                    reason=f.reason,
                    disputable_amount=f.disputable_amount,
                    route=where,
                    evidence=f.evidence,
                    exception=exception,
                    decided_by=f.decided_by,
                    deciding_file=f.deciding_file,
                    calculation=f.calculation,
                )
            )
            if where == "analyst":
                ctx.decide(f.deduction_id, "analyst", str(exception))
        filed = sum(1 for r in records if r.route == "auto_filed")
        analyst = sum(1 for r in records if r.route == "analyst")
        summary = (
            f"{filed} auto-filed within the limit of {limit:,.2f}, "
            f"{analyst} to the analyst, "
            f"{sum(1 for r in records if r.route == 'none')} not disputed"
        )
        ctx.note(summary)
        return ctx.result(
            RouteByLimitsOutput(
                records=records, auto_filed=filed, analyst=analyst, summary=summary
            )
        )
