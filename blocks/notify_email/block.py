"""notify_email: tell people what a run did, by writing an email to the outbox.

A general block: any use case can put it after any step. It builds the message (subject,
body, and the records as a CSV attachment) and writes it as an .eml file in the outbox.
It never opens a mail connection. Sending a written message is the platform's job, and
only to an allow-list. In a dry run nothing is written; the record shows what would be.
"""

from __future__ import annotations

import csv
import io
import re
from email.message import EmailMessage
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from contract.block import Block, BlockContext, BlockResult

ADDRESS = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
When = Literal["always", "when_records", "on_failure"]


class NotifyEmailInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    subject: str = ""
    body: str = ""
    records: list[dict[str, Any]] = Field(default_factory=list)
    failed: bool = False
    # What a step before it said, used when there is no body: filled in by the flow.
    summary: str = ""
    error: str = ""


class NotifyEmailOutput(BaseModel):
    written: bool = False
    recipients: list[str] = Field(default_factory=list)
    file: str = ""
    skipped: str = ""
    summary: str = ""


class NotifyEmailSettings(BaseModel):
    recipients: list[str] = Field(default_factory=list)
    when: When = "always"
    subject: str = "Run finished"
    sender: str = "noreply@example.com"
    attach_records: bool = True
    max_recipients: int = Field(default=10, ge=1)
    file_name: str = "notification"


def _csv(records: list[dict[str, Any]]) -> str:
    columns: list[str] = []
    for r in records:
        columns += [k for k in r if k not in columns]
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=columns, lineterminator="\n")
    writer.writeheader()
    for r in records:
        writer.writerow({k: "" if r.get(k) is None else r.get(k) for k in columns})
    return out.getvalue()


class NotifyEmail(Block[NotifyEmailInput, NotifyEmailOutput]):
    name = "notify_email"
    input_model = NotifyEmailInput
    output_model = NotifyEmailOutput
    settings_model = NotifyEmailSettings

    def run(
        self, inputs: NotifyEmailInput, ctx: BlockContext
    ) -> BlockResult[NotifyEmailOutput]:
        settings = NotifyEmailSettings.model_validate(ctx.settings)
        to = [a.strip().lower() for a in settings.recipients if a.strip()]
        bad = [a for a in to if not ADDRESS.match(a)]

        def skip(why: str) -> BlockResult[NotifyEmailOutput]:
            ctx.note(f"no email: {why}")
            return ctx.result(
                NotifyEmailOutput(skipped=why, summary=f"no email: {why}")
            )

        if not to:
            return skip("no recipient")
        if bad:
            return skip(f"not an email address: {', '.join(bad)}")
        if len(to) > settings.max_recipients:
            return skip(f"more than {settings.max_recipients} recipients")
        if settings.when == "on_failure" and not inputs.failed:
            return skip("the run did not fail")
        if settings.when == "when_records" and not inputs.records:
            return skip("nothing to report")

        message = EmailMessage()
        message["From"] = settings.sender
        message["To"] = ", ".join(to)
        subject = inputs.subject or (
            f"{settings.subject}: failed" if inputs.failed else settings.subject
        )
        message["Subject"] = " ".join(subject.split())
        said = "\n\n".join(t for t in (inputs.summary, inputs.error) if t)
        message.set_content(inputs.body or said or "See the attachment.")
        if settings.attach_records and inputs.records:
            message.add_attachment(
                _csv(inputs.records).encode("utf-8"),
                maintype="text",
                subtype="csv",
                filename=f"{settings.file_name}.csv",
            )
        file = f"{settings.file_name}.eml"
        if ctx.outbox is None:
            return skip("no outbox")
        ctx.outbox.write(file, message.as_string())
        summary = f"email to {len(to)} written to the outbox as {file}"
        if ctx.dry_run:
            summary = f"dry run: would write {file} for {len(to)} recipients"
        ctx.decide(
            file, "written", f"{len(inputs.records)} records, {len(to)} recipients"
        )
        ctx.note(summary)
        return ctx.result(
            NotifyEmailOutput(
                written=not ctx.dry_run, recipients=to, file=file, summary=summary
            )
        )
