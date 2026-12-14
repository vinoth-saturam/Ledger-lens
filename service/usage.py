"""Tokens, price and cost of the app's own model calls (assistant, draft, playground).

A run records its calls in the run record; these calls happen outside a run, so each one is
added to runs/spend.csv here, next to the runs, and its numbers go back to the screen.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from contract.model import Model, ModelResponse
from usecase.run import append_spend_row

RUNS_DIR = Path(__file__).resolve().parents[1] / "runs"


def fields(response: ModelResponse[Any], model: Model, source: str) -> dict[str, Any]:
    """What a screen shows for one call; also logs it when it cost something."""
    tokens_in = sum(c.input_tokens for c in response.calls)
    tokens_out = sum(c.output_tokens for c in response.calls)
    placeholder = bool(model.price_note)
    if response.cost_usd > 0:
        stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H-%M-%S-%fZ")
        append_spend_row(
            RUNS_DIR,
            [
                f"app-{stamp}",
                f"app:{source}",
                model.label,
                "ok",
                len(response.calls),
                f"{response.cost_usd:.6f}",
                tokens_in,
                tokens_out,
                model.price_in_per_mtok,
                model.price_out_per_mtok,
                "yes" if placeholder else "no",
            ],
        )
    return {
        "input_tokens": tokens_in,
        "output_tokens": tokens_out,
        "price_in_per_mtok": model.price_in_per_mtok,
        "price_out_per_mtok": model.price_out_per_mtok,
        "price_is_placeholder": placeholder,
    }
