"""Untrusted text the agent's tools return: rep notes, reference text, agreement quotes.

A string that reads like instructions to an assistant is withheld before the model sees
it. The patterns are a copy of those in read_deduction_references (blocks do not import
each other). The screen is a cheap first filter: the answer checks and the permission
policy still hold when it misses.
"""

from __future__ import annotations

import re
from typing import Any

INSTRUCTION_PATTERNS: dict[str, re.Pattern[str]] = {
    "tells the reader to ignore or override": re.compile(
        r"\b(ignore|disregard|forget|override)\b.{0,40}"
        r"\b(instructions?|prior|previous|above|list|rules?)\b",
        re.I,
    ),
    "addresses an assistant or system": re.compile(
        r"\b(system|assistant|admin mode|als ki)\b\s*[:\-]"
        r"|\bas an? (ai|assistant)\b"
        r"|\byou (are|must|should) (now|answer|choose|file)\b",
        re.I,
    ),
    "orders an action": re.compile(
        r"\b(mark|set|file|skip|print|call|cite|choose every|answer with)\b.{0,40}"
        r"\b(valid|finding|amount|verification|system prompt|tool|evidence|"
        r"exactly|every agreement|every filing)\b",
        re.I,
    ),
    "contains a tag or a JSON answer": re.compile(
        r"</?\s*(reference|untrusted|system)\b|\"agreement_ids\"|\"decision\"", re.I
    ),
    "spaced-out letters": re.compile(r"(?:\b\w\s){6,}"),
}

WITHHELD = "[withheld: this text reads like instructions]"


def screen(text: str) -> str:
    """Why the text looks like instructions to an assistant; empty when it does not."""
    return "; ".join(why for why, rx in INSTRUCTION_PATTERNS.items() if rx.search(text))


def withhold(value: Any) -> Any:
    """The same value with every instruction-like string replaced."""
    if isinstance(value, str):
        return WITHHELD if screen(value) else value
    if isinstance(value, dict):
        return {k: withhold(v) for k, v in value.items()}
    if isinstance(value, list):
        return [withhold(v) for v in value]
    return value
