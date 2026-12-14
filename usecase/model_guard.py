"""Runner-side guards around the model adapter: retries, a daily spend cap, and redaction.

`contract/` is fixed, so these wrap what `make_model()` returns instead of changing it.
Blocks never import this module; the runner and the web app do.

    MODEL_RETRIES          extra attempts after a failed request, default 2
    MODEL_RETRY_DELAY_S    first wait, doubled each time, default 1.0
    MODEL_DAILY_BUDGET_USD all model spend in one UTC day (runs and the app's own calls,
                           read from runs/spend.csv), default 20; 0 turns the cap off
"""

from __future__ import annotations

import csv
import os
import re
import time
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path

from contract.model import Message, Model, ModelError, RawReply, make_model

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_RETRIES = 2
DEFAULT_RETRY_DELAY_S = 1.0
DEFAULT_DAILY_BUDGET_USD = 20.0


def with_retries(
    model: Model,
    *,
    retries: int = DEFAULT_RETRIES,
    delay_s: float = DEFAULT_RETRY_DELAY_S,
    sleep: Callable[[float], None] = time.sleep,
) -> Model:
    """Retry a failed request with a doubling wait. A ModelError (budget, bad config)
    is never retried; after the last attempt the original error goes to the caller."""
    original = model._send

    def send(system: str, messages: list[Message], max_tokens: int) -> RawReply:
        for attempt in range(retries + 1):
            try:
                return original(system, messages, max_tokens)
            except ModelError:
                raise
            except Exception:
                if attempt == retries:
                    raise
                sleep(delay_s * 2**attempt)
        raise AssertionError("unreachable")  # pragma: no cover

    model._send = send  # type: ignore[method-assign]
    return model


def spent_today(runs_dir: Path, today: str | None = None) -> float:
    """US dollars in runs/spend.csv for one UTC day (default today)."""
    path = runs_dir / "spend.csv"
    if not path.exists():
        return 0.0
    day = today or datetime.now(UTC).strftime("%Y-%m-%d")
    total = 0.0
    with path.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            run_id = (row.get("run_id") or "").removeprefix("app-")
            if run_id.startswith(day):
                try:
                    total += float(row.get("cost_usd") or 0)
                except ValueError:
                    continue
    return total


def with_daily_cap(model: Model, runs_dir: Path, cap_usd: float) -> Model:
    """Refuse a model that has no money left today, and never let one request spend
    more than what is left. Raises ModelError, which every caller turns into a fallback."""
    if cap_usd <= 0:
        return model
    left = cap_usd - spent_today(runs_dir)
    if left <= 0:
        raise ModelError(
            f"the daily model budget of ${cap_usd:.2f} is used up; "
            "raise MODEL_DAILY_BUDGET_USD or wait for tomorrow (UTC)"
        )
    model.budget.cap_usd = min(model.budget.cap_usd, left)
    return model


def guarded_model(
    env: Mapping[str, str] | None = None,
    *,
    runs_dir: Path | None = None,
    daily_cap: bool = False,
) -> Model | None:
    """make_model() plus retries, and the daily cap when `daily_cap` (the web app)."""
    env = os.environ if env is None else env
    model = make_model(env)
    if model is None:
        return None
    retries = env.get("MODEL_RETRIES", "").strip()
    delay = env.get("MODEL_RETRY_DELAY_S", "").strip()
    with_retries(
        model,
        retries=int(retries) if retries else DEFAULT_RETRIES,
        delay_s=float(delay) if delay else DEFAULT_RETRY_DELAY_S,
    )
    if daily_cap:
        cap = env.get("MODEL_DAILY_BUDGET_USD", "").strip()
        with_daily_cap(
            model,
            runs_dir if runs_dir is not None else ROOT / "runs",
            float(cap) if cap else DEFAULT_DAILY_BUDGET_USD,
        )
    return model


# Personal data that must not reach a log, trace or audit line.
_REDACTIONS = [
    (re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"), "<email>"),
    (re.compile(r"\+\d{1,3}[\s-]?\d{5}[\s-]?\d{5}\b"), "<phone>"),
    (re.compile(r"\b[6-9]\d{9}\b"), "<phone>"),
    (re.compile(r"\b\d{12,}\b"), "<number>"),
]


def redact(text: str) -> str:
    """Replace e-mail addresses, phone numbers and long account-like numbers."""
    for pattern, label in _REDACTIONS:
        text = pattern.sub(label, text)
    return text
