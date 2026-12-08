"""The analyst's work: what may be done with a case, and what each action records.

This is the exception route of a Process Automation use case, not an approval step. A
finding within the filing limit is filed with no one watching; the cases here are the ones
the system must not or could not file on its own, and what a person does with them.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from blocks.file_disputes.block import (
    DeductionRecord,
    EffectiveTerms,
    idempotency_key,
    pack_name,
    pack_text,
)
from service import audit
from service.config import Config
from service.models import (
    OPEN_CASE_STATUSES,
    Case,
    CaseEvent,
    Dataset,
    Dispute,
    Run,
    RunFinding,
    User,
    utcnow,
)

WORKERS = ("admin", "analyst")


class ActionError(ValueError):
    """An action the case's state or the user's role does not allow."""


@dataclass(frozen=True)
class Action:
    from_statuses: tuple[str, ...]
    to_status: str  # "" keeps the status
    roles: tuple[str, ...]
    note_required: bool
    label: str


ACTIONS = {
    "start_review": Action(
        ("open", "waiting_info"), "in_review", WORKERS, False, "Start review"
    ),
    "request_info": Action(
        ("open", "in_review"), "waiting_info", WORKERS, True, "Ask for information"
    ),
    "file_dispute": Action(
        OPEN_CASE_STATUSES, "dispute_filed", WORKERS, False, "File dispute"
    ),
    "accept_deduction": Action(
        OPEN_CASE_STATUSES, "accepted", WORKERS, True, "Accept the deduction"
    ),
    "reopen": Action(("accepted", "resolved"), "open", WORKERS, True, "Reopen"),
    "add_note": Action(
        (*OPEN_CASE_STATUSES, "dispute_filed", "accepted", "resolved"),
        "",
        (*WORKERS, "account_manager"),
        True,
        "Add note",
    ),
}


def allowed_actions(case: Case, user: User) -> list[dict[str, Any]]:
    return [
        {"id": key, "label": a.label, "note_required": a.note_required}
        for key, a in ACTIONS.items()
        if case.status in a.from_statuses and user.role in a.roles
    ]


def add_event(
    db: Session,
    case: Case,
    action: str,
    *,
    user_id: int | None = None,
    run_id: int | None = None,
    from_status: str = "",
    note: str = "",
) -> None:
    db.add(
        CaseEvent(
            case_id=case.id,
            user_id=user_id,
            run_id=run_id,
            action=action,
            from_status=from_status,
            to_status=case.status,
            note=note,
        )
    )


def outbox_dir(config: Config, dataset: Dataset) -> Path:
    return config.outbox_root / dataset.name


def record_of(finding: RunFinding, amount: Decimal) -> DeductionRecord:
    return DeductionRecord.model_validate(
        {
            "deduction_id": finding.deduction_id,
            "retailer_id": finding.retailer_id,
            "month": finding.month,
            "date": finding.deducted_on,
            "agreement_ids": finding.agreement_ids,
            "finding": finding.finding,
            "reason": finding.reason,
            "disputable_amount": float(amount),
            "route": "analyst",
            "evidence": finding.evidence,
            "exception": finding.exception or None,
            "decided_by": finding.decided_by,
            "deciding_file": finding.deciding_file or None,
            "calculation": finding.calculation,
        }
    )


def write_manual_pack(
    db: Session,
    config: Config,
    case: Case,
    amount: Decimal,
    user: User,
    note: str,
) -> tuple[str, str, str]:
    """The evidence pack for a dispute a person files. It stays on this machine."""
    finding = db.get(RunFinding, case.finding_id)
    run = db.get(Run, finding.run_id) if finding else None
    dataset = db.get(Dataset, case.dataset_id)
    if finding is None or run is None or dataset is None:
        raise ActionError("the finding behind this case is missing")
    record = record_of(finding, amount)
    terms = {
        a["agreement_id"]: EffectiveTerms.model_validate(a) for a in run.agreements
    }
    deduction = {
        "invoice_id": finding.invoice_id,
        "date": finding.deducted_on,
        "period_start": f"{finding.month}-01",
        "period_end": f"month {finding.month}",
        "amount": f"{finding.amount_deducted:.2f}",
        "stores_cited": finding.stores_cited,
        "reference_text": finding.reference_text,
    }
    key = idempotency_key(record)
    text = pack_text(record, deduction, terms, key)
    text += (
        "\n## Filed by an analyst\n"
        f"- By: {user.name}\n"
        f"- Held because: {finding.exception or 'n/a'}\n"
        f"- Note: {note or 'n/a'}\n"
    )
    folder = outbox_dir(config, dataset)
    folder.mkdir(parents=True, exist_ok=True)
    name = pack_name(case.deduction_id)
    (folder / name).write_text(text, encoding="utf-8")
    return name, text, key


def act(
    db: Session,
    config: Config,
    case: Case,
    user: User,
    action: str,
    *,
    note: str = "",
    amount: Decimal | None = None,
) -> None:
    spec = ACTIONS.get(action)
    if spec is None:
        raise ActionError("unknown action")
    if user.role not in spec.roles:
        raise ActionError("your role cannot do this")
    if case.status not in spec.from_statuses:
        raise ActionError(f"not possible while the case is {case.status}")
    note = note.strip()
    if spec.note_required and not note:
        raise ActionError("add a note that says why")
    before = case.status
    if action == "file_dispute":
        value = case.disputable_amount if amount is None else amount
        value = value.quantize(Decimal("0.01"))
        if not Decimal(0) < value <= case.amount_deducted:
            raise ActionError(
                "enter an amount above 0 and no more than the amount deducted"
            )
        # Departing from what the rules found needs a reason on record.
        agrees = case.finding in ("invalid", "partial")
        if (not agrees or value != case.disputable_amount) and not note:
            raise ActionError("add a note: this differs from what the rules found")
        name, text, key = write_manual_pack(db, config, case, value, user, note)
        dispute = db.scalar(select(Dispute).where(Dispute.case_id == case.id))
        if dispute is None:
            dispute = Dispute(case_id=case.id)
            db.add(dispute)
        dispute.run_id = None
        dispute.amount = value
        dispute.status = "filed"
        dispute.recovered_amount = Decimal(0)
        dispute.filed_by = user.id
        dispute.filed_at = utcnow()
        dispute.pack_file = name
        dispute.pack_text = text
        dispute.idempotency_key = key
    if spec.to_status:
        case.status = spec.to_status
        case.assignee_id = user.id
    case.updated_at = utcnow()
    add_event(db, case, action, user_id=user.id, from_status=before, note=note)
    audit.record(
        db,
        user.id,
        f"case.{action}",
        "case",
        case.id,
        deduction_id=case.deduction_id,
        amount=str(amount) if amount is not None else None,
    )


def set_dispute_status(
    db: Session,
    dispute: Dispute,
    user: User,
    status: str,
    *,
    recovered: Decimal | None = None,
    note: str = "",
) -> None:
    """What happened after filing. Only an open (filed) dispute changes."""
    if user.role not in WORKERS:
        raise ActionError("your role cannot do this")
    if dispute.status != "filed":
        raise ActionError(f"this dispute is already {dispute.status}")
    if status not in ("won", "lost", "withdrawn", "written_off"):
        raise ActionError("unknown status")
    note = note.strip()
    if status in ("withdrawn", "written_off") and not note:
        raise ActionError("add a note that says why")
    value = Decimal(0)
    if status == "won":
        value = dispute.amount if recovered is None else recovered
        value = value.quantize(Decimal("0.01"))
        if not Decimal(0) < value <= dispute.amount:
            raise ActionError("the recovered amount is above 0 and at most the claim")
    dispute.status = status
    dispute.recovered_amount = value
    dispute.updated_at = utcnow()
    case = db.get(Case, dispute.case_id)
    if case is not None:
        case.updated_at = utcnow()
        add_event(
            db,
            case,
            f"dispute_{status}",
            user_id=user.id,
            from_status=case.status,
            note=note,
        )
    audit.record(
        db,
        user.id,
        f"dispute.{status}",
        "dispute",
        dispute.id,
        recovered=str(value),
    )
