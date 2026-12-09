from __future__ import annotations

import email
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from contract.block import make_context

from .block import NotifyEmail, NotifyEmailInput

ROWS = [{"id": "D1", "amount": 10.5}, {"id": "D2", "amount": None}]


def run(
    tmp_path: Path, settings: dict[str, Any], dry_run: bool = False, **inp: Any
) -> Any:
    ctx = make_context(settings=settings, dry_run=dry_run, outbox_dir=tmp_path)
    return NotifyEmail().run(NotifyEmailInput(**inp), ctx).output


def test_writes_an_email_with_the_records_attached(tmp_path: Path) -> None:
    out = run(
        tmp_path, {"recipients": ["A@x.com"]}, subject="Done", body="Hi", records=ROWS
    )
    assert out.written and out.recipients == ["a@x.com"]
    msg = email.message_from_string((tmp_path / "notification.eml").read_text())
    assert msg["Subject"] == "Done" and msg["To"] == "a@x.com"
    csv_part = [p for p in msg.walk() if p.get_filename() == "notification.csv"][0]
    payload = csv_part.get_payload(decode=True)
    assert isinstance(payload, bytes)
    assert payload.decode().splitlines() == [
        "id,amount",
        "D1,10.5",
        "D2,",
    ]


def test_dry_run_writes_nothing(tmp_path: Path) -> None:
    out = run(tmp_path, {"recipients": ["a@x.com"]}, dry_run=True)
    assert not out.written and "would write" in out.summary
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    ("settings", "inp", "why"),
    [
        ({}, {}, "no recipient"),
        ({"recipients": ["nope"]}, {}, "not an email address"),
        ({"recipients": ["a@x.com"], "when": "on_failure"}, {}, "did not fail"),
        ({"recipients": ["a@x.com"], "when": "when_records"}, {}, "nothing to report"),
        (
            {"recipients": ["a@x.com"], "max_recipients": 1}
            | {"recipients": ["a@x.com", "b@x.com"]},
            {},
            "more than 1",
        ),
    ],
)
def test_skips_with_a_reason(
    tmp_path: Path, settings: dict[str, Any], inp: dict[str, Any], why: str
) -> None:
    out = run(tmp_path, settings, **inp)
    assert not out.written and why in out.skipped
    assert list(tmp_path.iterdir()) == []


def test_on_failure_sends_when_failed(tmp_path: Path) -> None:
    out = run(tmp_path, {"recipients": ["a@x.com"], "when": "on_failure"}, failed=True)
    assert out.written


def test_input_refuses_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        NotifyEmailInput.model_validate({"colour": "red"})
