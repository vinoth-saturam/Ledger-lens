"""classify_rep_notes: does a rep's free-text note deny the display or the promo price?

Rules only, no model. A note denies the display (or the price) when one of its clauses
names the mechanic and says it was not there, or matches a listed phrase. Wording that
may or may not deny ("display partly built, rest missing") is flagged `unclear`, never
guessed. Notes about anything else ("no parking") deny nothing. Only visits with a flag
are returned; shelf share is never touched, and a note can only turn a ticked box off,
which compute_compliance_kpis enforces.
"""

from __future__ import annotations

import datetime as dt
import re

from pydantic import BaseModel, ConfigDict

from contract.block import Block, BlockContext, BlockResult

DISPLAY_NOUNS = (
    "display",
    "end-cap",
    "end cap",
    "endcap",
    "gondola",
    "floor stand",
    "stand",
    "aisle end",
)
PRICE_NOUNS = (
    "promo price",
    "promotional price",
    "promo tag",
    "price cut",
    "price reduction",
    "price tag",
    "tpr",
    "offer price",
    "discount",
)
NEGATION_RE = re.compile(
    r"\b(no|not|without|missing|absent|never|none|empty|removed|gone|lacking|"
    r"unbuilt|isn't|wasn't|aren't|weren't|hasn't|haven't|didn't|doesn't|don't)\b",
    re.I,
)
BENIGN_RE = re.compile(
    r"\bno (issues?|problems?|damage|complaints?|concerns?|gaps?)\b|"
    r"\bnothing (wrong|missing)\b|\bnot a problem\b",
    re.I,
)
CLAUSE_RE = re.compile(r"[.;\n,]|\bbut\b|\bhowever\b|\balthough\b|\bthen\b", re.I)


class NoteFlag(BaseModel):
    visit_id: str
    store_id: str
    date: dt.date
    denies_display: bool = False
    denies_price: bool = False
    unclear: bool = False
    quote: str | None = None


class ClassifyRepNotesInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ClassifyRepNotesOutput(BaseModel):
    note_flags: list[NoteFlag]
    unclear: int
    notes_read: int = 0
    summary: str = ""


class ClassifyRepNotesSettings(BaseModel):
    deny_display_phrases: list[str] = [
        "no display",
        "display not",
        "display was not",
        "display missing",
        "display absent",
        "no end-cap",
        "no endcap",
        "no end cap",
        "end-cap empty",
        "end-cap not",
        "end-cap missing",
        "gondola end not",
        "floor stand missing",
        "no floor stand",
        "no gondola",
        "not set up",
        "not in place",
    ]
    deny_price_phrases: list[str] = [
        "regular price",
        "normal price",
        "full price",
        "list price",
        "usual price",
        "promo price not",
        "no promo price",
        "no promotional price",
        "promotional price not",
        "price cut not",
        "no price cut",
        "price not reduced",
        "tpr tags missing",
        "no tpr",
        "promo tags missing",
    ]
    hedge_words: list[str] = [
        "partly",
        "partially",
        "half",
        "later",
        "eventually",
        "delayed",
        "being set up",
        "being built",
        "incomplete",
        "damaged",
        "not sure",
        "maybe",
        "might",
        "possibly",
        "unsure",
    ]


def clauses(note: str) -> list[str]:
    return [c.strip() for c in CLAUSE_RE.split(note) if c.strip()]


def judge(
    clause: str, nouns: tuple[str, ...], phrases: list[str], hedges: list[str]
) -> str:
    """'deny', 'unclear' or '' for one clause and one mechanic."""
    low = BENIGN_RE.sub(" ", clause.lower())
    named = any(re.search(rf"\b{re.escape(n)}s?\b", low) for n in nouns)
    by_phrase = any(p.lower() in low for p in phrases)
    by_negation = named and bool(NEGATION_RE.search(low))
    if not (by_phrase or by_negation):
        return ""
    if any(h in low for h in hedges):
        return "unclear"
    return "deny"


def spans_clauses(note: str, nouns: tuple[str, ...], hedges: list[str]) -> bool:
    """The mechanic, a hedge and a negation all appear, but in different clauses."""
    low = BENIGN_RE.sub(" ", note.lower())
    named = any(re.search(rf"\b{re.escape(n)}s?\b", low) for n in nouns)
    return named and any(h in low for h in hedges) and bool(NEGATION_RE.search(low))


def classify(note: str, settings: ClassifyRepNotesSettings) -> NoteFlag | None:
    display = price = unclear = False
    quote: str | None = None
    mechanics = (
        (DISPLAY_NOUNS, settings.deny_display_phrases, True),
        (PRICE_NOUNS, settings.deny_price_phrases, False),
    )
    for nouns, phrases, is_display in mechanics:
        verdicts = [
            (c, judge(c, nouns, phrases, settings.hedge_words)) for c in clauses(note)
        ]
        denied = next((c for c, v in verdicts if v == "deny"), None)
        doubtful = next((c for c, v in verdicts if v == "unclear"), None)
        if denied:
            display, price = display or is_display, price or not is_display
            quote = quote or denied
        elif doubtful or spans_clauses(note, nouns, settings.hedge_words):
            unclear = True
            quote = quote or doubtful or note.strip()
    if not (display or price or unclear):
        return None
    return NoteFlag(
        visit_id="",
        store_id="",
        date=dt.date.min,
        denies_display=display,
        denies_price=price,
        unclear=unclear,
        quote=quote,
    )


class ClassifyRepNotes(Block[ClassifyRepNotesInput, ClassifyRepNotesOutput]):
    name = "classify_rep_notes"
    input_model = ClassifyRepNotesInput
    output_model = ClassifyRepNotesOutput
    settings_model = ClassifyRepNotesSettings

    def run(
        self, inputs: ClassifyRepNotesInput, ctx: BlockContext
    ) -> BlockResult[ClassifyRepNotesOutput]:
        settings = ClassifyRepNotesSettings.model_validate(ctx.settings)
        rows = ctx.store.query(
            "SELECT visit_id, store_id, date, rep_notes FROM clean.visits "
            "WHERE rep_notes IS NOT NULL AND trim(rep_notes) <> '' ORDER BY visit_id"
        )
        flags: list[NoteFlag] = []
        for row in rows:
            flag = classify(str(row["rep_notes"]), settings)
            if flag is None:
                continue
            flag.visit_id = str(row["visit_id"])
            flag.store_id = str(row["store_id"])
            flag.date = row["date"]
            flags.append(flag)
            what = "unclear" if flag.unclear else "denies"
            ctx.decide(flag.visit_id, what, flag.quote or "")
        unclear = sum(1 for f in flags if f.unclear)
        summary = (
            f"{len(rows)} notes read: "
            f"{sum(1 for f in flags if f.denies_display)} deny the display, "
            f"{sum(1 for f in flags if f.denies_price)} deny the price, {unclear} unclear"
        )
        ctx.note(summary)
        return ctx.result(
            ClassifyRepNotesOutput(
                note_flags=flags, unclear=unclear, notes_read=len(rows), summary=summary
            )
        )
