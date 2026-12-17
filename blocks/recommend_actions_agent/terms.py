"""The facts of the promotion agreements themselves.

The terms in force are a step's output, not a table, so there is nothing to query: code works the
figures out here, in the same shape as the prepared questions in facts.py.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from pydantic import BaseModel, Field

from .facts import Priority, Question, Total

AGREEMENTS = "agreements"  # the name an area lists to have them read
Row = dict[str, Any]


class EffectiveTerms(BaseModel):
    """The fields of EffectiveTerms the advice reads; others (the quotes) are ignored."""

    agreement_id: str
    retailer_id: str
    mechanic: str
    start: dt.date
    end: dt.date
    stores: list[str]
    monthly_fee: float
    threshold_pct: float
    source_file: dict[str, str] = Field(default_factory=dict)
    amendments: list[str] = Field(default_factory=list)
    needs_review: bool = False


@dataclass(frozen=True)
class TermFacts:
    """Each total with its figures, and each question with its rows, worth most first."""

    totals: list[tuple[Total, Row]] = field(default_factory=list)
    asked: list[tuple[Question, list[Row]]] = field(default_factory=list)


def _fees(some: list[EffectiveTerms]) -> Decimal:
    return sum((Decimal(str(a.monthly_fee)) for a in some), Decimal(0))


def _per_store(some: list[EffectiveTerms]) -> Decimal:
    stores = sum(len(a.stores) for a in some)
    each = _fees(some) / stores if stores else Decimal(0)
    return each.quantize(Decimal("0.01"), ROUND_HALF_UP)


def _grouped(
    some: list[EffectiveTerms], key: Callable[[EffectiveTerms], str]
) -> dict[str, list[EffectiveTerms]]:
    out: dict[str, list[EffectiveTerms]] = {}
    for a in some:
        out.setdefault(key(a), []).append(a)
    return out


def _total(title: str, says: str) -> Total:
    return Total(AGREEMENTS, title, "", says)


def _question(
    title: str, action: str, why: str, impact: str, priority: Priority, goal: Any
) -> Question:
    return Question(AGREEMENTS, title, "", action, why, priority, goal, impact)


def read_terms(agreements: list[EffectiveTerms], as_of: dt.date | None) -> TermFacts:
    """as_of: the run's "today". None leaves out what depends on it."""
    found = TermFacts()
    if not agreements:
        return found
    ranked = sorted(agreements, key=lambda a: (-a.monthly_fee, a.agreement_id))
    amended = [a for a in ranked if a.amendments]
    unsure = [a for a in ranked if a.needs_review]
    found.totals.append(
        (
            _total(
                "All promotion agreements",
                "{agreements} agreements with {retailers} retailers carry {monthly_fee} of "
                "fees a month when all of them run; amendments changed {amended} of them.",
            ),
            {
                "agreements": len(ranked),
                "retailers": len({a.retailer_id for a in ranked}),
                "monthly_fee": _fees(ranked),
                "fee_per_store_a_month": _per_store(ranked),
                "amended": len(amended),
                "need_review": len(unsure),
            },
        )
    )
    running = [a for a in ranked if as_of and a.start <= as_of <= a.end]
    if as_of:
        found.totals.append(
            (
                _total(
                    f"Agreements by date, on {as_of.isoformat()}",
                    "In force now: {in_force}, at {monthly_fee_in_force} a month. Ended: {ended}."
                    if running
                    else "None of them is in force now; {ended} have ended.",
                ),
                {
                    "in_force": len(running),
                    "monthly_fee_in_force": _fees(running),
                    "ended": sum(1 for a in ranked if a.end < as_of),
                    "not_started": sum(1 for a in ranked if a.start > as_of),
                },
            )
        )

    def about(a: EffectiveTerms, **more: Any) -> Row:
        return {
            "agreement_id": a.agreement_id,
            "retailer_id": a.retailer_id,
            "mechanic": a.mechanic,
            "monthly_fee": a.monthly_fee,
            **more,
        }

    if unsure:
        found.asked.append(
            (
                _question(
                    "Agreements whose terms need a person to check them",
                    "Check the terms of agreement {agreement_id} with retailer {retailer_id}.",
                    "Its text could not be read with confidence, and {monthly_fee} a month "
                    "depends on it.",
                    "A deduction can only be judged against terms that are certain.",
                    "high",
                    "strengthen_proof",
                ),
                [about(a) for a in unsure],
            )
        )
    by_mechanic = _grouped(ranked, lambda a: a.mechanic)
    usual = {m: _per_store(some) for m, some in by_mechanic.items()}
    dear = sorted(
        (a for a in ranked if a.stores and _per_store([a]) > usual[a.mechanic]),
        key=lambda a: (-_per_store([a]), a.agreement_id),
    )
    if dear:
        found.asked.append(
            (
                _question(
                    "Agreements with the highest fee per store",
                    "Ask retailer {retailer_id} for a lower fee before renewing agreement "
                    "{agreement_id}.",
                    "It costs {fee_per_store} per store a month; {mechanic} agreements cost "
                    "{usual_fee_per_store} on average.",
                    "A fee nearer the average frees promotion money for what pays.",
                    "high",
                    "cut_spend",
                ),
                [
                    about(
                        a,
                        stores=len(a.stores),
                        fee_per_store=_per_store([a]),
                        usual_fee_per_store=usual[a.mechanic],
                    )
                    for a in dear
                ],
            )
        )
    if as_of:
        # What ends next while something still runs; otherwise what ended last
        next_up = sorted(running, key=lambda a: (a.end, -a.monthly_fee, a.agreement_id))
        over = sorted(
            (a for a in ranked if a.end < as_of),
            key=lambda a: (-a.end.toordinal(), -a.monthly_fee, a.agreement_id),
        )
        if next_up:
            question = _question(
                "Agreements in force that end next",
                "Decide on the renewal of agreement {agreement_id} with retailer "
                "{retailer_id}.",
                "It ends on {end} and costs {monthly_fee} a month.",
                "Deciding on its results in time avoids paying again for what did not work.",
                "medium",
                "cut_spend",
            )
        else:
            question = _question(
                "Agreements that ended last",
                "Decide whether agreement {agreement_id} with retailer {retailer_id} is "
                "worth renewing.",
                "It ended on {end} and cost {monthly_fee} a month.",
                "Renewing only what worked stops paying again for what did not.",
                "medium",
                "cut_spend",
            )
        rows = [about(a, end=a.end) for a in next_up or over]
        if rows:
            found.asked.append((question, rows))
    lenient = sorted(
        ranked, key=lambda a: (a.threshold_pct, -a.monthly_fee, a.agreement_id)
    )
    if lenient[0].threshold_pct < lenient[-1].threshold_pct:
        found.asked.append(
            (
                _question(
                    "Agreements that ask the least of the stores",
                    "Ask retailer {retailer_id} for a higher compliance threshold when "
                    "{agreement_id} is renewed.",
                    "{monthly_fee} a month is owed once {compliance_threshold_pct} of the "
                    "visited stores comply.",
                    "A stricter agreement gets more stores to run what the fee pays for.",
                    "medium",
                    "fix_execution",
                ),
                [about(a, compliance_threshold_pct=a.threshold_pct) for a in lenient],
            )
        )
    if amended:
        found.asked.append(
            (
                _question(
                    "Agreements changed by an amendment",
                    "Confirm the amended terms of agreement {agreement_id} with retailer "
                    "{retailer_id}.",
                    "An amendment changed its {changed}, and {monthly_fee} a month rests on "
                    "the terms in force.",
                    "Both sides working from the same terms leaves fewer deductions to dispute.",
                    "low",
                    "strengthen_proof",
                ),
                [
                    about(
                        a,
                        amendments=len(a.amendments),
                        changed=" and ".join(
                            term.replace("_pct", "").replace("_", " ")
                            for term, name in sorted(a.source_file.items())
                            if "_amend_" in name
                        )
                        or "wording",
                    )
                    for a in amended
                ],
            )
        )
    for title, groups, name in (
        ("Fees by mechanic", by_mechanic, "mechanic"),
        ("Fees by retailer", _grouped(ranked, lambda a: a.retailer_id), "retailer_id"),
    ):
        found.asked.append(
            (
                Question(AGREEMENTS, title, ""),
                [
                    {
                        name: key,
                        "agreements": len(some),
                        "monthly_fee": _fees(some),
                        "fee_per_store": _per_store(some),
                    }
                    for key, some in sorted(
                        groups.items(), key=lambda g: (-_fees(g[1]), g[0])
                    )
                ],
            )
        )
    return found
