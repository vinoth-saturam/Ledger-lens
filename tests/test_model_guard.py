"""Retries, the daily spend cap and redaction around the model adapter."""

from __future__ import annotations

from pathlib import Path

import pytest

from contract.model import FakeModel, ModelError
from usecase.model_guard import (
    guarded_model,
    redact,
    spent_today,
    with_daily_cap,
    with_retries,
)

HEADER = "run_id,usecase,model,status,model_calls,cost_usd\n"


def _flaky(failures: int, error: Exception) -> tuple[FakeModel, list[int]]:
    model = FakeModel(["ok"] * 5)
    real = model._send
    seen: list[int] = []

    def send(system, messages, max_tokens):  # type: ignore[no-untyped-def]
        seen.append(1)
        if len(seen) <= failures:
            raise error
        return real(system, messages, max_tokens)

    model._send = send  # type: ignore[method-assign]
    return model, seen


def test_a_failed_request_is_retried_with_a_doubling_wait() -> None:
    model, seen = _flaky(2, TimeoutError("slow"))
    waits: list[float] = []
    with_retries(model, retries=2, delay_s=1.0, sleep=waits.append)
    assert model.complete([{"role": "user", "content": "hi"}]).text == "ok"
    assert len(seen) == 3
    assert waits == [1.0, 2.0]


def test_the_last_failure_reaches_the_caller_as_a_model_error() -> None:
    model, seen = _flaky(9, TimeoutError("slow"))
    with_retries(model, retries=2, delay_s=0, sleep=lambda _: None)
    with pytest.raises(ModelError):
        model.complete([{"role": "user", "content": "hi"}])
    assert len(seen) == 3


def test_a_model_error_is_not_retried() -> None:
    model, seen = _flaky(9, ModelError("bad config"))
    with_retries(model, retries=2, delay_s=0, sleep=lambda _: None)
    with pytest.raises(ModelError):
        model.complete([{"role": "user", "content": "hi"}])
    assert len(seen) == 1


def test_spend_counts_runs_and_app_calls_of_today_only(tmp_path: Path) -> None:
    (tmp_path / "spend.csv").write_text(
        HEADER
        + "2026-12-14T01-00-00-000000Z,shelfguard,m,ok,1,1.5\n"
        + "app-2026-12-14T02-00-00-000000Z,app:playground,m,ok,1,0.5\n"
        + "2026-12-13T23-59-00-000000Z,shelfguard,m,ok,1,9.0\n",
        encoding="utf-8",
    )
    assert spent_today(tmp_path, "2026-12-14") == pytest.approx(2.0)
    assert spent_today(tmp_path / "none", "2026-12-14") == 0.0


def test_the_daily_cap_limits_a_request_and_then_refuses(tmp_path: Path) -> None:
    from datetime import UTC, datetime

    today = datetime.now(UTC).strftime("%Y-%m-%d")
    spend = tmp_path / "spend.csv"
    spend.write_text(
        HEADER + f"{today}T01-00-00-000000Z,x,m,ok,1,7.0\n", encoding="utf-8"
    )
    model = FakeModel([])
    model.budget.cap_usd = 10.0
    assert with_daily_cap(model, tmp_path, 8.0).budget.cap_usd == pytest.approx(1.0)
    with pytest.raises(ModelError, match="daily model budget"):
        with_daily_cap(FakeModel([]), tmp_path, 5.0)
    assert with_daily_cap(FakeModel([]), tmp_path, 0).budget.cap_usd > 0  # 0 = off


def test_offline_stays_offline() -> None:
    assert guarded_model({}) is None


def test_personal_data_is_redacted_but_ids_and_amounts_are_kept() -> None:
    text = (
        "mail ravi.k@example.com, call +91 98765 43210 or 9876543210, "
        "account 123456789012345; D0001 filed 8,544,536.20 at 2026-12-14T07-39-01-968753Z"
    )
    out = redact(text)
    assert (
        "example.com" not in out
        and "9876543210" not in out
        and "123456789012345" not in out
    )
    assert "<email>" in out and "<phone>" in out and "<number>" in out
    assert "D0001 filed 8,544,536.20 at 2026-12-14T07-39-01-968753Z" in out
