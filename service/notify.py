"""Tell people what a live run did, by email.

The message is always written to the outbox as a .eml file with the findings attached.
It is also sent only when EMAIL_MODE=smtp, and then only to addresses on the allow-list.
Dispute packs are never attached: they stay in the outbox.
"""

from __future__ import annotations

import csv
import email
import io
import logging
import re
import smtplib
import ssl
from email import policy
from email.message import EmailMessage
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from service.config import Config
from service.models import Notification, Run, RunFinding, UseCase

logger = logging.getLogger("shelfguard.notify")
ADDRESS = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
WHEN = ("Every live run", "When cases are held", "When a run fails")
MAX_RECIPIENTS = 10
FOLDER = "notifications"


def settings_of(spec: dict[str, Any]) -> tuple[list[str], str]:
    """The Trigger step's recipients and when to tell them."""
    for node in (spec.get("graph") or {}).get("nodes", []):
        if node.get("type") == "trigger":
            config = node.get("config") or {}
            raw = config.get("notify") or []
            addresses = [str(a).strip().lower() for a in raw if str(a).strip()]
            when = str(config.get("notify_on") or WHEN[0])
            return addresses[:MAX_RECIPIENTS], when
    return [], WHEN[0]


def _allowed(address: str, allow: tuple[str, ...]) -> bool:
    return any(
        address == a or (a.startswith("@") and address.endswith(a)) for a in allow
    )


def _csv(findings: list[RunFinding]) -> bytes:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(
        ["deduction_id", "retailer_id", "month", "amount_deducted", "agreement_ids",
         "finding", "reason", "disputable_amount", "route", "held_because"]
    )  # fmt: skip
    for f in findings:
        writer.writerow(
            [f.deduction_id, f.retailer_id, f.month, f.amount_deducted,
             "|".join(f.agreement_ids), f.finding, f.reason, f.disputable_amount,
             f.route, f.exception]
        )  # fmt: skip
    return out.getvalue().encode("utf-8")


def _count(run: Run, route: str) -> int:
    for group in run.summary.get("by_route", []):
        if group["key"] == route:
            return int(group["count"])
    return 0


CARD = "core-notify_email"


def has_card(spec: dict[str, Any]) -> bool:
    """Whether the flow has an Email notify card. It then does the telling, and the Trigger's
    "Email these people" setting stays quiet, so nobody is emailed twice."""
    nodes = (spec.get("graph") or {}).get("nodes", [])
    return any(n.get("type") == CARD and not n.get("off") for n in nodes)


def send_cards(
    db: Session,
    config: Config,
    run: Run,
    outputs: dict[str, Any],
    outbox: Path,
) -> list[Notification]:
    """The emails Email notify cards wrote to the outbox during a live run: sent in smtp mode,
    to the allow-list, like every other email, and listed under Monitor."""
    if run.mode != "live":
        return []
    found = []
    for step_id, output in outputs.items():
        if not step_id.startswith(CARD) or not getattr(output, "written", False):
            continue
        path = outbox / output.file
        if not path.is_file():
            continue
        message = email.message_from_bytes(path.read_bytes(), policy=policy.SMTP)
        note = Notification(
            use_case_id=run.use_case_id,
            run_id=run.id,
            recipients=list(output.recipients),
            subject=str(message["Subject"] or "")[:200],
            status="failed",
            file=str(path.relative_to(config.outbox_root))
            if path.is_relative_to(config.outbox_root)
            else path.name,
        )
        db.add(note)
        db.flush()
        found.append(dispatch(config, note, message, list(output.recipients)))
    return found


def after_run(db: Session, config: Config, run: Run) -> Notification | None:
    """Called when a live run ends. None when nobody asked to be told."""
    use_case = db.get(UseCase, run.use_case_id) if run.use_case_id else None
    if run.mode != "live" or use_case is None or has_card(use_case.spec):
        return None
    to, when = settings_of(use_case.spec)
    held = _count(run, "analyst")
    if (
        not to
        or (when == WHEN[1] and not held)
        or (when == WHEN[2] and run.status == "ok")
    ):
        return None
    findings = list(
        db.scalars(
            select(RunFinding)
            .where(RunFinding.run_id == run.id)
            .order_by(RunFinding.deduction_id)
        )
    )
    if run.status == "ok":
        filed = run.summary.get("packs_written", 0)
        subject = f"ShelfGuard run {run.id}: {filed} disputes filed, {held} held"
        body = (
            f"{use_case.name}\n\n"
            f"Live run {run.id} finished.\n"
            f"Deductions checked: {run.summary.get('deductions', 0)}\n"
            f"Disputable amount (INR): {run.summary.get('disputable', 0):,.2f}\n"
            f"New disputes filed: {filed}\n"
            f"Held for the analyst: {held}\n\n"
            "The findings are attached. Open the Studio to decide the held cases.\n"
        )
    else:
        subject = f"ShelfGuard run {run.id} failed"
        body = f"{use_case.name}\n\nLive run {run.id} failed:\n" + "\n".join(run.errors)
    attachment = _csv(findings) if findings else None
    return deliver(
        db, config, to, subject, body, attachment,
        name=f"run_{run.id}", use_case_id=use_case.id, run_id=run.id,
    )  # fmt: skip


def deliver(
    db: Session,
    config: Config,
    to: list[str],
    subject: str,
    body: str,
    attachment: bytes | None = None,
    *,
    name: str,
    use_case_id: int | None = None,
    run_id: int | None = None,
) -> Notification:
    settings = config.email
    note = Notification(
        use_case_id=use_case_id, run_id=run_id, recipients=to,
        subject=subject[:200], status="failed",
    )  # fmt: skip
    db.add(note)
    db.flush()
    bad = [a for a in to if not ADDRESS.match(a)]
    if bad or not to:
        note.detail = (
            f"not an email address: {', '.join(bad)}" if bad else "no recipient"
        )
        return note

    message = EmailMessage()
    message["From"] = settings.sender
    message["To"] = ", ".join(to)
    message["Subject"] = " ".join(subject.split())
    message.set_content(body)
    if attachment is not None:
        message.add_attachment(
            attachment, maintype="text", subtype="csv", filename=f"{name}_findings.csv"
        )
    folder = config.outbox_root / FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}_{note.id}.eml"
    path.write_bytes(bytes(message))
    note.file = f"{FOLDER}/{path.name}"
    return dispatch(config, note, message, to)


def dispatch(
    config: Config, note: Notification, message: EmailMessage, to: list[str]
) -> Notification:
    """A message already in the outbox: send it only in smtp mode, and only to the allow-list."""
    settings = config.email
    note.status = "written"
    note.detail = "written to the outbox; not sent (EMAIL_MODE=outbox)"
    if settings.mode != "smtp":
        return note

    refused = [a for a in to if not _allowed(a, settings.allow)]
    if refused:
        note.status = "failed"
        note.detail = f"not sent: {', '.join(refused)} is not in EMAIL_ALLOWED_TO"
        return note
    try:
        _send(config, message)
    except (OSError, smtplib.SMTPException) as exc:
        logger.warning("email %s not sent: %s", note.id, type(exc).__name__)
        note.status = "failed"
        note.detail = f"not sent: {type(exc).__name__}. The copy is in the outbox"
        return note
    note.status = "sent"
    note.detail = f"sent through {settings.host}"
    return note


def _send(config: Config, message: EmailMessage) -> None:
    settings = config.email
    context = ssl.create_default_context()
    if settings.port == 465:
        server: smtplib.SMTP = smtplib.SMTP_SSL(
            settings.host, settings.port, timeout=20, context=context
        )
    else:
        server = smtplib.SMTP(settings.host, settings.port, timeout=20)
    with server:
        if settings.port != 465:
            server.starttls(context=context)  # never send the password in the clear
        if settings.user:
            server.login(settings.user, settings.password)
        server.send_message(message)
