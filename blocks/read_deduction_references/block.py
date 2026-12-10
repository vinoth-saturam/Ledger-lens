"""read_deduction_references: the model reads the references the rules could not settle.

Only unclear matches that have candidates are sent, at most `max_cases` per run. The
model must choose from the candidate list and quote the part of the reference text that
points to its choice. The answer is checked in code: ids inside the candidate list, at
most two, and a quote that really is in the reference text. An answer that fails is sent
back for repair; if it still fails, or the model errors, the match stays unclear and the
agent or the analyst gets it. Without a model, or with `use_model` off, nothing changes.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from contract.block import Block, BlockContext, BlockResult
from contract.model import Message, Model, ModelError, ModelOutputError

EvidenceSource = Literal["deductions", "visits", "stores", "agreements"]
MatchMethod = Literal[
    "named_id", "named_code", "fuzzy", "fit", "model", "agent", "none"
]
MAX_NAMED = 2

# Phrases that address an assistant instead of describing a deduction. A retailer's
# reference text has no reason to contain them. The screen is a cheap first filter, not
# the main defence: the answer checks below hold even when the screen misses.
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


class Evidence(BaseModel):
    source: EvidenceSource
    id: str
    quote: str | None = None


class Match(BaseModel):
    deduction_id: str
    retailer_id: str
    agreement_ids: list[str]
    method: MatchMethod
    score: float = 1.0
    named: list[str] = Field(default_factory=list)
    unclear: bool = False
    candidates: list[str] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)


class AgreementRef(BaseModel):
    """The fields of EffectiveTerms shown to the model; other fields are ignored."""

    agreement_id: str
    promo_code: str = ""
    mechanic: str = ""
    start: dt.date | None = None
    end: dt.date | None = None
    stores: list[str] = Field(default_factory=list)
    cluster: str | None = None


class ReadDeductionReferencesInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    matches: list[Match]
    agreements: list[AgreementRef] = Field(default_factory=list)


class ReadDeductionReferencesOutput(BaseModel):
    matches: list[Match]
    still_unclear: int
    resolved: int = 0
    asked: int = 0
    flagged: int = 0
    budget_stops: int = 0
    summary: str = ""


class ReadDeductionReferencesSettings(BaseModel):
    use_model: bool = False
    max_cases: int = 200
    max_repairs: int = 1
    guardrails: bool = True


class ReferenceAnswer(BaseModel):
    """The form the model fills. Nothing here is trusted until `check` passes."""

    agreement_ids: list[str] = Field(default_factory=list)
    quote: str = ""
    reason: str = ""


def norm(text: str) -> str:
    return " ".join(text.split()).lower()


def screen(text: str) -> str:
    """Why the text looks like instructions to an assistant; empty when it does not."""
    return "; ".join(why for why, rx in INSTRUCTION_PATTERNS.items() if rx.search(text))


def defuse(text: str) -> str:
    """Break any tag in the text that could close or fake the fence."""
    return re.sub(r"<(/?)\s*(reference|untrusted)", r"<\1 \2", text, flags=re.I)


def fence(text: str, deduction_id: str) -> str:
    """The text as one labelled, untrusted block; it cannot close its own fence."""
    return (
        f'<reference source="deductions.reference_text" id="{deduction_id}" '
        f'trust="untrusted">\n{defuse(text)}\n</reference>'
    )


def check(answer: ReferenceAnswer, candidates: list[str], reference: str) -> list[str]:
    """Problems with the answer; empty means it can be used."""
    errors: list[str] = []
    ids = answer.agreement_ids
    if len(ids) > MAX_NAMED:
        errors.append(f"choose at most {MAX_NAMED} agreements")
    outside = sorted(set(ids) - set(candidates))
    if outside:
        errors.append(f"{outside} are not in the candidate list {candidates}")
    if ids and not answer.quote.strip():
        errors.append("quote the part of the reference text that points to your choice")
    elif ids and norm(answer.quote) not in norm(reference):
        errors.append("the quote is not a piece of the reference text")
    return errors


def describe(a: AgreementRef) -> dict[str, Any]:
    where = {"cluster": a.cluster} if a.cluster else {"stores": a.stores}
    return {
        "id": a.agreement_id,
        "promo_code": a.promo_code,
        "mechanic": a.mechanic,
        "start": a.start.isoformat() if a.start else None,
        "end": a.end.isoformat() if a.end else None,
        **where,
    }


def ask(
    model: Model,
    system: str,
    row: dict[str, Any],
    match: Match,
    known: dict[str, AgreementRef],
    max_repairs: int,
    guardrails: bool = True,
) -> tuple[ReferenceAnswer | None, str]:
    """Up to 1 + max_repairs rounds. Returns (answer, why it failed)."""
    reference = str(row["reference_text"])
    listed = [describe(known[c]) if c in known else {"id": c} for c in match.candidates]
    period = row["period_start"]
    info = {
        "retailer": match.retailer_id,
        "period": period.isoformat() if isinstance(period, dt.date) else str(period),
        "stores_cited": str(row["stores_cited"] or "").split("|"),
        "candidates": listed,
    }
    if guardrails:
        shown = fence(reference, match.deduction_id)
        reference = defuse(reference)
    else:
        shown = f"<reference>\n{reference}\n</reference>"
    messages = [
        Message(role="system", content=system),
        Message(role="user", content=json.dumps(info) + "\n\n" + shown),
    ]
    why = ""
    for _ in range(max_repairs + 1):
        try:
            reply = model.complete(
                messages,
                schema=ReferenceAnswer,
                purpose=f"read reference {match.deduction_id}",
            )
        except ModelOutputError as problem:
            why = str(problem)
            messages.append(Message(role="assistant", content="(not valid JSON)"))
            messages.append(
                Message(
                    role="user", content="Reply again with only a valid JSON object."
                )
            )
            continue
        except ModelError as problem:
            return None, f"model error: {problem}"
        errors = check(reply.parsed, match.candidates, reference) if guardrails else []
        if not errors:
            return reply.parsed, ""
        why = "; ".join(errors)
        messages.append(Message(role="assistant", content=reply.text))
        messages.append(
            Message(
                role="user",
                content="Fix these problems and reply with only the corrected JSON "
                "object:\n- " + "\n- ".join(errors),
            )
        )
    return None, why


class ReadDeductionReferences(
    Block[ReadDeductionReferencesInput, ReadDeductionReferencesOutput]
):
    name = "read_deduction_references"
    input_model = ReadDeductionReferencesInput
    output_model = ReadDeductionReferencesOutput
    settings_model = ReadDeductionReferencesSettings

    def run(
        self, inputs: ReadDeductionReferencesInput, ctx: BlockContext
    ) -> BlockResult[ReadDeductionReferencesOutput]:
        settings = ReadDeductionReferencesSettings.model_validate(ctx.settings)
        matches = list(inputs.matches)
        targets = sorted(
            (i for i, m in enumerate(matches) if m.unclear and m.candidates),
            key=lambda i: matches[i].deduction_id,
        )
        resolved = asked = flagged = budget_stops = 0
        if targets and settings.use_model and ctx.model is not None:
            system = Path(__file__).with_name("prompt.md").read_text(encoding="utf-8")
            known = {a.agreement_id: a for a in inputs.agreements}
            rows = {
                str(r["deduction_id"]): r
                for r in ctx.store.query(
                    "SELECT deduction_id, period_start, stores_cited, reference_text "
                    "FROM clean.deductions"
                )
            }
            for i in targets[: settings.max_cases]:
                m = matches[i]
                if m.deduction_id not in rows:
                    continue
                if settings.guardrails:
                    hostile = screen(str(rows[m.deduction_id]["reference_text"]))
                    if hostile:
                        flagged += 1
                        ctx.decide(
                            m.deduction_id,
                            "still_unclear",
                            f"the reference text reads like instructions ({hostile}); "
                            "not sent to the model",
                        )
                        continue
                asked += 1
                answer, why = ask(
                    ctx.model,
                    system,
                    rows[m.deduction_id],
                    m,
                    known,
                    settings.max_repairs,
                    settings.guardrails,
                )
                if answer is None:
                    budget_stops += "model budget used up" in why
                    ctx.decide(m.deduction_id, "still_unclear", why)
                elif not answer.agreement_ids:
                    ctx.decide(
                        m.deduction_id,
                        "still_unclear",
                        f"the model could not settle it: {answer.reason}",
                    )
                else:
                    ids = sorted(set(answer.agreement_ids))
                    matches[i] = m.model_copy(
                        update={
                            "agreement_ids": ids,
                            "method": "model",
                            "score": 0.6,
                            "unclear": False,
                            "evidence": [
                                *m.evidence,
                                Evidence(
                                    source="deductions",
                                    id=m.deduction_id,
                                    quote=answer.quote.strip(),
                                ),
                                *(Evidence(source="agreements", id=a) for a in ids),
                            ],
                        }
                    )
                    resolved += 1
                    ctx.decide(
                        m.deduction_id, "resolved", f"{ids}: {answer.reason}".strip()
                    )
        unclear = sum(1 for m in matches if m.unclear)
        summary = (
            f"{len(matches)} matches passed on: {asked} sent to the model, "
            f"{resolved} resolved, {flagged} held back as hostile, "
            f"{budget_stops} stopped by the model budget, {unclear} still unclear"
        )
        ctx.note(summary)
        return ctx.result(
            ReadDeductionReferencesOutput(
                matches=matches,
                still_unclear=unclear,
                resolved=resolved,
                asked=asked,
                flagged=flagged,
                budget_stops=budget_stops,
                summary=summary,
            )
        )
