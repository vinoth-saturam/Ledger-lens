"""match_deductions: which agreement does each deduction belong to?

The statement's rule. A reference that names an id or promo code of the deduction's own
retailer picks that agreement (up to two). One that names only codes found in no
agreement of its retailer has no agreement. Only a reference that names nothing is
fitted, by retailer, cited stores and the period month. Doubtful cases are marked
unclear with their candidates, never guessed.

A name of an unreadable agreement beside a readable one is unclear too, with both as
candidates: half a two-promotion deduction is never judged alone.

A name that is one typing slip away from an id or code of the retailer (OCR-style swap such
as A0O3, a dropped or extra character, a stray space) is not fitted: it is unclear, with the
agreements it could be as candidates. Fitting would silently pick whatever agreement happens
to cover the cited stores. The same holds beside a clean name: when a second agreement could
still be named (a mistyped id next to a clean one), the match is unclear with both as
candidates, never half of a two-promotion deduction. With `near_miss` off the block behaves as
it did before.
"""

from __future__ import annotations

import datetime as dt
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from contract.block import Block, BlockContext, BlockResult

EvidenceSource = Literal["deductions", "visits", "stores", "agreements"]
MatchMethod = Literal[
    "named_id", "named_code", "fuzzy", "fit", "model", "agent", "none"
]
REF_ID_RE = re.compile(r"(?<![A-Za-z0-9])[Aa]-?(\d{3})(?![A-Za-z0-9])")
REF_CODE_RE = re.compile(r"(?<![A-Za-z0-9])([A-Za-z]{3})-?(\d{4})(?![A-Za-z0-9])")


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


class EffectiveTerms(BaseModel):
    """The fields of EffectiveTerms that matching reads; others are ignored."""

    agreement_id: str
    retailer_id: str
    promo_code: str
    start: dt.date
    end: dt.date
    stores: list[str]


class MatchDeductionsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    agreements: list[EffectiveTerms]
    unreadable: list[str] = Field(default_factory=list)


class MatchDeductionsOutput(BaseModel):
    matches: list[Match]
    unclear: int
    summary: str = ""


class MatchDeductionsSettings(BaseModel):
    fit_when_unnamed: bool = True
    max_agreements: int = 2
    near_miss: bool = True


def month_number(day: dt.date) -> int:
    return day.year * 12 + day.month


TOKEN_RE = re.compile(r"[A-Za-z0-9]+")
LOOKALIKES = {
    frozenset("O0"),
    frozenset("L1"),
    frozenset("I1"),
    frozenset("S5"),
    frozenset("B8"),
}
MIN_TOKEN = 3


def one_slip(token: str, target: str) -> bool:
    """True when `token` is `target` with one swapped, dropped or extra character (not equal)."""
    if token == target:
        return False
    if len(token) == len(target):
        wrong = [(a, b) for a, b in zip(token, target, strict=True) if a != b]
        return len(wrong) == 1 and frozenset(wrong[0]) in LOOKALIKES
    if len(token) == len(target) - 1:
        return any(target[:i] + target[i + 1 :] == token for i in range(len(target)))
    if len(token) == len(target) + 1:
        return any(token[:i] + token[i + 1 :] == target for i in range(len(token)))
    return False


def near_agreements(text: str, mine: list[EffectiveTerms]) -> list[str]:
    """Agreements of this retailer whose id or code the text almost names."""
    words = [w.upper() for w in TOKEN_RE.findall(text)]
    # Two or three words run together ("A 043", "KMV 4821") name an id after a stray space.
    joined = [a + b for a, b in zip(words, words[1:], strict=False)]
    joined += [a + b + c for a, b, c in zip(words, words[1:], words[2:], strict=False)]
    found = set()
    for a in mine:
        for target in (a.agreement_id.upper(), a.promo_code.upper()):
            if target in joined or any(
                one_slip(s, target) for s in words + joined if len(s) >= MIN_TOKEN
            ):
                found.add(a.agreement_id)
    return sorted(found)


def match_one(
    row: dict[str, object],
    mine: list[EffectiveTerms],
    unreadable: set[str],
    settings: MatchDeductionsSettings,
) -> Match:
    did = str(row["deduction_id"])
    retailer = str(row["retailer_id"])
    text = str(row["reference_text"] or "")
    ids = {f"A{m.group(1)}" for m in REF_ID_RE.finditer(text)}
    codes = {(m.group(1) + m.group(2)).upper() for m in REF_CODE_RE.finditer(text)}
    evidence = [Evidence(source="deductions", id=did, quote=text or None)]

    def made(
        method: MatchMethod,
        agreement_ids: list[str],
        score: float,
        named: list[str],
        unclear: bool = False,
        candidates: list[str] | None = None,
    ) -> Match:
        return Match(
            deduction_id=did,
            retailer_id=retailer,
            agreement_ids=agreement_ids,
            method=method,
            score=score,
            named=named,
            unclear=unclear,
            candidates=candidates or [],
            evidence=evidence
            + [Evidence(source="agreements", id=a) for a in agreement_ids],
        )

    hit = sorted(
        a.agreement_id for a in mine if a.agreement_id in ids or a.promo_code in codes
    )
    if hit:
        by_id = any(a in ids for a in hit)
        named = sorted(
            {a for a in hit if a in ids}
            | {
                a.promo_code
                for a in mine
                if a.agreement_id in hit and a.promo_code in codes
            }
        )
        if len(hit) > settings.max_agreements:
            return made("none", [], 0.0, named, True, hit)
        # A name left over after the readable agreements may belong to a file we could not
        # read (a promo code of one has no code we can see). Matching only the readable half
        # would judge a two-promotion deduction against half its stores and fee.
        left = (ids | codes) - set(named)
        hidden = sorted(ids & unreadable) or (sorted(unreadable) if left else [])
        if hidden and (ids & unreadable or any(c in left for c in codes)):
            return made("none", [], 0.0, sorted(ids | codes), True, hit + hidden)
        # A second name mistyped beside a clean one ("A095 ... a1 02") would otherwise leave a
        # two-promotion deduction matched to half its agreements and judged on half its stores.
        if settings.near_miss and len(hit) < settings.max_agreements:
            extra = [a for a in near_agreements(text, mine) if a not in hit]
            if extra:
                return made("none", [], 0.0, named, True, sorted(hit + extra))
        return made("named_id" if by_id else "named_code", hit, 1.0, named)
    if settings.near_miss:
        near = near_agreements(text, mine)
        if near:
            return made("none", [], 0.0, [], True, near)
    named_unknown = sorted(ids | codes)
    if named_unknown:
        maybe = sorted(ids & unreadable)
        if maybe:
            return made("none", [], 0.0, named_unknown, True, maybe)
        return made("none", [], 1.0, named_unknown)
    if not settings.fit_when_unnamed:
        return made("none", [], 0.0, [], True)
    cited = set(str(row["stores_cited"] or "").split("|"))
    period = row["period_start"]
    assert isinstance(period, dt.date)
    p = month_number(period)
    fits = sorted(
        a.agreement_id
        for a in mine
        if cited <= set(a.stores) and month_number(a.start) <= p <= month_number(a.end)
    )
    if len(fits) > settings.max_agreements:
        return made("fit", [], 0.0, [], True, fits)
    if fits:
        return made("fit", fits, 0.7, [])
    if unreadable:
        return made("none", [], 0.0, [], True, sorted(unreadable))
    return made("none", [], 1.0, [])


class MatchDeductions(Block[MatchDeductionsInput, MatchDeductionsOutput]):
    name = "match_deductions"
    input_model = MatchDeductionsInput
    output_model = MatchDeductionsOutput
    settings_model = MatchDeductionsSettings

    def run(
        self, inputs: MatchDeductionsInput, ctx: BlockContext
    ) -> BlockResult[MatchDeductionsOutput]:
        settings = MatchDeductionsSettings.model_validate(ctx.settings)
        by_retailer: dict[str, list[EffectiveTerms]] = {}
        for a in inputs.agreements:
            by_retailer.setdefault(a.retailer_id, []).append(a)
        unreadable = set(inputs.unreadable)
        rows = ctx.store.query(
            "SELECT deduction_id, retailer_id, period_start, stores_cited, "
            "reference_text FROM clean.deductions ORDER BY deduction_id"
        )
        matches = [
            match_one(
                row, by_retailer.get(str(row["retailer_id"]), []), unreadable, settings
            )
            for row in rows
        ]
        unclear = sum(1 for m in matches if m.unclear)
        for m in matches:
            if m.unclear:
                ctx.decide(m.deduction_id, "unclear", f"candidates {m.candidates}")
        summary = (
            f"{len(matches)} deductions matched: "
            f"{sum(1 for m in matches if m.agreement_ids)} to an agreement, "
            f"{sum(1 for m in matches if not m.agreement_ids and not m.unclear)} to none, "
            f"{unclear} unclear"
        )
        ctx.note(summary)
        return ctx.result(
            MatchDeductionsOutput(matches=matches, unclear=unclear, summary=summary)
        )
