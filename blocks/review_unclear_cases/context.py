"""Context management for the agent: three ways to give it a case.

    ondemand  a compact case brief; the agent fetches terms, visits and compliance with
              its tools, and keeps every result in its history (the default)
    compact   the same, but results older than the last few are cut to a short summary
              before each model call, so the history stops growing with every step
    upfront   the brief plus the whole case file (the deduction, every candidate
              agreement, their compliance and the visits of every store in scope) in
              the first message; the baseline "all text up front"

Only `compact` changes what the model sees mid-case; it never touches the brief, so the
reference text and the quote it must copy are always in view.
"""

from __future__ import annotations

import json
import time
from collections.abc import Sequence
from typing import Any

from contract.agent import Tool
from contract.model import Message, MessageLike, Model, ModelError, RawReply

from .tools import Scope

RESULT_PREFIX = "Result of "


def summarise(text: str, chars: int) -> str:
    """An older tool result cut to its first `chars` characters, marked as cut."""
    if len(text) <= chars:
        return text
    head, _, body = text.partition("\n")
    room = max(chars - len(head), 0)
    dropped = len(body) - room
    if dropped <= 0:
        return text
    return f"{head}\n{body[:room]} ... [{dropped} more characters of this older result were dropped]"


def compact_messages(
    messages: Sequence[MessageLike], keep: int, chars: int
) -> list[Message]:
    """Keep the system prompt, the case brief and the last `keep` tool results whole."""
    msgs = [
        m if isinstance(m, Message) else Message.model_validate(m) for m in messages
    ]
    results = [
        i
        for i, m in enumerate(msgs)
        if m.role == "user" and m.content.startswith(RESULT_PREFIX)
    ]
    old = set(results[: max(len(results) - keep, 0)])
    return [
        m.model_copy(update={"content": summarise(m.content, chars)}) if i in old else m
        for i, m in enumerate(msgs)
    ]


class CompactingModel(Model):
    """Passes every call to `inner` after cutting its older tool results.

    Calls, budget and prices are the inner model's own, so the run record counts every
    call once."""

    def __init__(self, inner: Model, *, keep: int, chars: int) -> None:
        super().__init__(inner.model_id)
        self.inner = inner
        self.keep = keep
        self.chars = chars
        self.provider = inner.provider
        self.calls = inner.calls
        self.budget = inner.budget

    def _send(self, system: str, messages: list[Message], max_tokens: int) -> RawReply:
        return self.inner._send(system, messages, max_tokens)

    def complete(
        self,
        messages: Sequence[MessageLike],
        *,
        schema: Any = None,
        max_tokens: int = 4000,
        purpose: str = "",
    ) -> Any:
        return self.inner.complete(
            compact_messages(messages, self.keep, self.chars),
            schema=schema,
            max_tokens=max_tokens,
            purpose=purpose,
        )


class DeadlineModel(Model):
    """Passes calls to `inner` until the case's time is used up, then refuses."""

    def __init__(self, inner: Model, *, seconds: float) -> None:
        super().__init__(inner.model_id)
        self.inner = inner
        self.deadline = time.monotonic() + seconds
        self.expired = False
        self.provider = inner.provider
        self.calls = inner.calls
        self.budget = inner.budget

    def _send(self, system: str, messages: list[Message], max_tokens: int) -> RawReply:
        return self.inner._send(system, messages, max_tokens)

    def complete(
        self,
        messages: Sequence[MessageLike],
        *,
        schema: Any = None,
        max_tokens: int = 4000,
        purpose: str = "",
    ) -> Any:
        if time.monotonic() >= self.deadline:
            self.expired = True
            raise ModelError("the case time limit is used up")
        return self.inner.complete(
            messages, schema=schema, max_tokens=max_tokens, purpose=purpose
        )


def dossier(tools: Sequence[Tool], scope: Scope, deduction_id: str) -> str:
    """The whole case file as one text, built with the agent's own (scoped) tools."""
    by_name = {t.name: t for t in tools}

    def call(name: str, **args: Any) -> object:
        tool = by_name[name]
        return tool.fn(tool.args_model.model_validate(args))

    parts = [("deduction", call("get_deduction", deduction_id=deduction_id))]
    for a in sorted(scope.agreement_ids):
        parts.append((f"agreement {a}", call("get_agreement", agreement_id=a)))
        parts.append(
            (
                f"compliance {a} {scope.month}",
                call("get_compliance", agreement_id=a, month=scope.month),
            )
        )
    for s in sorted(scope.store_ids):
        parts.append(
            (
                f"visits {s} {scope.month}",
                call("get_visits", store_id=s, month=scope.month),
            )
        )
    return "\n".join(
        f"[{title}] {json.dumps(body, default=str)}" for title, body in parts
    )
