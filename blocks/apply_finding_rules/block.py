"""apply_finding_rules: the statement's seven rules, in order, for every deduction.

The first rule that applies decides: 1 no agreement, 2 duplicate, 3 outside dates,
4 wrong stores, 5 insufficient evidence, 6 below compliance, 7 over fee. Otherwise the
deduction is valid. Money is computed here with Decimal, never by a model. Every finding
carries the evidence the statement asks for (the deciding file of each agreement and the
visit or earlier deduction behind it) and marks the cases that are unclear or must go to
the analyst. Run twice: once on the rules' own matches, once on the agent's corrected
inputs (store overrides, handoffs, resolved).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from contract.block import Block, BlockContext, BlockResult

Mechanic = Literal["display", "shelf_placement", "price_cut"]
FindingValue = Literal[
    "valid", "invalid", "partial", "no_agreement", "insufficient_evidence"
]
ReasonValue = Literal[
    "duplicate", "outside_dates", "wrong_stores", "below_compliance", "over_fee", ""
]
EvidenceSource = Literal["deductions", "visits", "stores", "agreements"]
ExceptionReason = Literal[
    "NO_AGREEMENT",
    "INSUFFICIENT_EVIDENCE",
    "MATCH_UNCLEAR",
    "TERMS_NEEDS_REVIEW",
    "AGENT_CAP",
    "AGENT_UNDECIDED",
    "MODEL_ERROR",
    "EVIDENCE_CHECK_FAILED",
    "OVER_LIMIT",
    "PER_RUN_CAP",
]
MatchMethod = Literal[
    "named_id", "named_code", "fuzzy", "fit", "model", "agent", "none"
]
DecidedBy = Literal["rules", "agent", "fallback"]
TermName = Literal[
    "retailer_id",
    "stores",
    "cluster",
    "products",
    "mechanic",
    "start",
    "end",
    "monthly_fee",
    "threshold_pct",
    "shelf_share_pct",
    "promo_code",
]
CENT = Decimal("0.01")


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
    """The fields of EffectiveTerms the rules read; others are ignored."""

    agreement_id: str
    retailer_id: str
    start: dt.date
    end: dt.date
    stores: list[str]
    monthly_fee: float
    threshold_pct: float
    source_file: dict[TermName, str]
    quotes: dict[TermName, str] = Field(default_factory=dict)
    needs_review: bool = False
    review_why: str = ""


class StoreOverride(BaseModel):
    agreement_id: str
    month: str
    store_id: str
    complies: bool
    why: str
    evidence: list[Evidence]


class AnalystHandoff(BaseModel):
    deduction_id: str
    exception: ExceptionReason
    why: str
    evidence: list[Evidence] = Field(default_factory=list)


class Finding(BaseModel):
    deduction_id: str
    agreement_ids: list[str]
    finding: FindingValue
    reason: ReasonValue
    disputable_amount: float
    evidence: list[Evidence]
    deciding_rule: int | None = None
    deciding_file: str | None = None
    calculation: str = ""
    decided_by: DecidedBy = "rules"
    unclear: bool = False
    unclear_why: str = ""
    exception: ExceptionReason | None = None


class ApplyFindingRulesInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    matches: list[Match]
    agreements: list[EffectiveTerms]
    store_overrides: list[StoreOverride] = Field(default_factory=list)
    handoffs: list[AnalystHandoff] = Field(default_factory=list)
    resolved: list[str] = Field(default_factory=list)


class ApplyFindingRulesOutput(BaseModel):
    findings: list[Finding]
    unclear: int
    summary: str = ""


class ApplyFindingRulesSettings(BaseModel):
    flag_unclear_notes: bool = True
    hold_ambiguous_model_matches: bool = True


@dataclass
class Check:
    """Compliance of one agreement in the deduction's month."""

    terms: EffectiveTerms
    in_scope: int
    visited: int
    complying: int
    alt_complying: int
    bad_visit: Evidence | None = None


@dataclass
class Decision:
    finding: FindingValue = "valid"
    reason: ReasonValue = ""
    amount: Decimal = Decimal("0.00")
    rule: int | None = None
    file: str | None = None
    calculation: str = ""
    evidence: list[Evidence] = field(default_factory=list)


def month_number(day: dt.date) -> int:
    return day.year * 12 + day.month


def money(value: Decimal) -> Decimal:
    return value.quantize(CENT, ROUND_HALF_UP)


def file_evidence(terms: EffectiveTerms, *names: TermName) -> list[Evidence]:
    """The base file, and the file that set each named term, with that term's line."""
    out = [Evidence(source="agreements", id=terms.agreement_id)]
    for name in names:
        file_id = terms.source_file.get(name)
        if file_id:
            out.append(
                Evidence(source="agreements", id=file_id, quote=terms.quotes.get(name))
            )
    return out


def dedupe(items: list[Evidence]) -> list[Evidence]:
    seen: set[tuple[str, str, str | None]] = set()
    out: list[Evidence] = []
    for e in items:
        key = (e.source, e.id, e.quote)
        if key not in seen:
            seen.add(key)
            out.append(e)
    return out


def stores_term(terms: EffectiveTerms) -> TermName:
    return "stores" if "stores" in terms.source_file else "cluster"


def decide(
    ded: dict[str, Any],
    terms_list: list[EffectiveTerms],
    checks: list[Check],
    duplicate_of: str | None,
) -> Decision:
    did = str(ded["deduction_id"])
    amount = Decimal(str(ded["amount"]))
    period = month_number(ded["period_start"])
    cited = {s for s in str(ded["stores_cited"] or "").split("|") if s}
    base = [Evidence(source="deductions", id=did)]
    for t in terms_list:
        base += [Evidence(source="agreements", id=t.agreement_id)]

    if duplicate_of is not None:  # rule 2
        return Decision(
            "invalid",
            "duplicate",
            amount,
            2,
            None,
            f"same agreements and period as {duplicate_of}, which is earlier",
            base + [Evidence(source="deductions", id=duplicate_of)],
        )

    outside = [
        t
        for t in terms_list
        if not month_number(t.start) <= period <= month_number(t.end)
    ]
    if outside:  # rule 3
        evidence = list(base)
        notes: list[str] = []
        deciding: str | None = None
        for t in outside:
            term: TermName = "start" if period < month_number(t.start) else "end"
            evidence += file_evidence(t, term)
            deciding = deciding or t.source_file.get(term, t.agreement_id)
            edge = t.start if term == "start" else t.end
            notes.append(
                f"{t.agreement_id}: period {period_label(period)} vs {term} {edge}"
            )
        return Decision(
            "invalid", "outside_dates", amount, 3, deciding, "; ".join(notes), evidence
        )

    union = {s for t in terms_list for s in t.stores}
    if not cited <= union:  # rule 4
        evidence = list(base)
        for t in terms_list:
            evidence += file_evidence(t, stores_term(t))
        evidence += [Evidence(source="stores", id=s) for s in sorted(cited - union)]
        first = terms_list[0]
        return Decision(
            "invalid",
            "wrong_stores",
            amount,
            4,
            first.source_file.get(stores_term(first), first.agreement_id),
            f"cited stores {sorted(cited - union)} are not in the agreement",
            evidence,
        )

    thin = [c for c in checks if c.visited * 2 < c.in_scope]
    if thin:  # rule 5
        note = "; ".join(
            f"{c.terms.agreement_id}: visited {c.visited} of {c.in_scope} stores"
            for c in thin
        )
        return Decision(
            "insufficient_evidence", "", Decimal("0.00"), 5, None, note, base
        )

    low = [
        c
        for c in checks
        if c.visited == 0 or c.complying * 100 < c.terms.threshold_pct * c.visited
    ]
    if low:  # rule 6
        evidence = list(base)
        notes = []
        for c in low:
            if c.bad_visit is not None:
                evidence.append(c.bad_visit)
            rate = (
                Decimal(c.complying) * 100 / Decimal(c.visited)
                if c.visited
                else Decimal(0)
            )
            notes.append(
                f"{c.terms.agreement_id}: {c.complying} of {c.visited} stores comply "
                f"({rate:.1f}% < {c.terms.threshold_pct:g}%)"
            )
        return Decision(
            "invalid", "below_compliance", amount, 6, None, "; ".join(notes), evidence
        )

    fee = sum((Decimal(str(t.monthly_fee)) for t in terms_list), Decimal("0"))
    if amount > fee:  # rule 7
        evidence = list(base)
        for t in terms_list:
            evidence += file_evidence(t, "monthly_fee")
        first = terms_list[0]
        return Decision(
            "partial",
            "over_fee",
            money(amount - fee),
            7,
            first.source_file.get("monthly_fee", first.agreement_id),
            f"{money(amount)} - {money(fee)} = {money(amount - fee)}",
            evidence,
        )
    return Decision("valid", "", Decimal("0.00"), None, None, "", base)


def period_label(number: int) -> str:
    year, month = divmod(number - 1, 12)
    return f"{year}-{month + 1:02d}"


def ambiguous_pick(match: Match | None, did: str) -> str:
    """Why a model or agent pick among several candidates must be confirmed by a person, or ""."""
    if match is None or match.unclear or match.method not in ("model", "agent"):
        return ""
    if len(match.candidates) <= len(match.agreement_ids):
        return ""
    return (
        f"{did}: the {match.method} chose {match.agreement_ids} from "
        f"{len(match.candidates)} candidates {match.candidates}; "
        "a person confirms the match before anything is filed"
    )


class ApplyFindingRules(Block[ApplyFindingRulesInput, ApplyFindingRulesOutput]):
    name = "apply_finding_rules"
    input_model = ApplyFindingRulesInput
    output_model = ApplyFindingRulesOutput
    settings_model = ApplyFindingRulesSettings

    def run(
        self, inputs: ApplyFindingRulesInput, ctx: BlockContext
    ) -> BlockResult[ApplyFindingRulesOutput]:
        settings = ApplyFindingRulesSettings.model_validate(ctx.settings)
        agreements = {a.agreement_id: a for a in inputs.agreements}
        matches = {m.deduction_id: m for m in inputs.matches}
        handoffs = {h.deduction_id: h for h in inputs.handoffs}
        resolved = set(inputs.resolved)
        overrides = {
            (o.agreement_id, o.month, o.store_id): o for o in inputs.store_overrides
        }
        deductions = ctx.store.query(
            "SELECT deduction_id, retailer_id, date, period_start, amount, stores_cited "
            "FROM clean.deductions ORDER BY deduction_id"
        )
        store_rows: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for row in ctx.store.query(
            "SELECT * FROM kpi.store_month_compliance ORDER BY store_id"
        ):
            store_rows.setdefault((row["agreement_id"], row["month"]), []).append(row)

        def terms_of(did: str) -> list[EffectiveTerms]:
            match = matches.get(did)
            ids = sorted(match.agreement_ids) if match else []
            return [agreements[a] for a in ids if a in agreements]

        # Rule 2 looks at the whole set: the later of two equal deductions is the duplicate.
        order = sorted(deductions, key=lambda d: (d["date"], d["deduction_id"]))
        first_seen: dict[tuple[tuple[str, ...], dt.date], str] = {}
        duplicate_of: dict[str, str] = {}
        for d in order:
            ids = tuple(t.agreement_id for t in terms_of(d["deduction_id"]))
            if not ids:
                continue
            key = (ids, d["period_start"])
            if key in first_seen:
                duplicate_of[d["deduction_id"]] = first_seen[key]
            else:
                first_seen[key] = d["deduction_id"]

        findings: list[Finding] = []
        for d in deductions:
            did = str(d["deduction_id"])
            terms_list = terms_of(did)
            month = str(d["period_start"])[:7]
            checks = [self._check(t, month, store_rows, overrides) for t in terms_list]
            if not terms_list:
                decision = Decision(
                    "no_agreement",
                    "",
                    Decimal("0.00"),
                    1,
                    None,
                    "no agreement matches the deduction",
                    [Evidence(source="deductions", id=did, quote=None)],
                )
            else:
                decision = decide(d, terms_list, checks, duplicate_of.get(did))
            unclear, why = self._unclear(
                matches.get(did), decision, checks, settings, did in resolved
            )
            held = ""
            if settings.hold_ambiguous_model_matches:
                held = ambiguous_pick(matches.get(did), did)
                if not held and decision.reason == "duplicate":
                    twin = duplicate_of.get(did, "")
                    held = ambiguous_pick(matches.get(twin), twin)
                    held = f"the earlier deduction {held}" if held else ""
            findings.append(
                self._finding(
                    did,
                    terms_list,
                    decision,
                    matches.get(did),
                    handoffs.get(did),
                    unclear,
                    why,
                    held,
                )
            )
        n_unclear = sum(1 for f in findings if f.unclear)
        counts: dict[str, int] = {}
        for f in findings:
            counts[f.finding] = counts.get(f.finding, 0) + 1
        summary = (
            f"{len(findings)} findings: "
            + ", ".join(f"{n} {k}" for k, n in sorted(counts.items()))
            + f"; {n_unclear} unclear"
        )
        ctx.note(summary)
        return ctx.result(
            ApplyFindingRulesOutput(
                findings=findings, unclear=n_unclear, summary=summary
            )
        )

    @staticmethod
    def _check(
        terms: EffectiveTerms,
        month: str,
        store_rows: dict[tuple[str, str], list[dict[str, Any]]],
        overrides: dict[tuple[str, str, str], StoreOverride],
    ) -> Check:
        rows = store_rows.get((terms.agreement_id, month), [])
        visited = [r for r in rows if r["visits"] > 0]
        complying = 0
        flips = 0
        bad: Evidence | None = None
        for r in visited:
            override = overrides.get((terms.agreement_id, month, r["store_id"]))
            complies = bool(r["complies"]) if override is None else override.complies
            if complies:
                complying += 1
                if r["note_unclear"] and override is None:
                    flips += 1
            elif bad is None:
                ids = str(r["override_visit_ids"] or r["visit_ids"]).split("|")
                bad = Evidence(
                    source="visits",
                    id=ids[0],
                    quote=r["note_quote"] if r["override_visit_ids"] else None,
                )
        return Check(
            terms,
            len(terms.stores),
            len(visited),
            complying,
            complying - flips,
            bad,
        )

    @staticmethod
    def _unclear(
        match: Match | None,
        decision: Decision,
        checks: list[Check],
        settings: ApplyFindingRulesSettings,
        resolved: bool,
    ) -> tuple[bool, str]:
        if resolved:
            return False, ""
        if match is None or match.unclear:
            cands = match.candidates if match else []
            return True, f"the match cannot be settled (candidates {cands})"
        decided_early = decision.rule is not None and decision.rule <= 6
        if settings.flag_unclear_notes and not decided_early:
            for c in checks:
                if (
                    c.visited
                    and c.alt_complying * 100 < c.terms.threshold_pct * c.visited
                ):
                    return (
                        True,
                        f"an unclear note could make {c.terms.agreement_id} fail "
                        "its compliance threshold",
                    )
        return False, ""

    @staticmethod
    def _finding(
        did: str,
        terms_list: list[EffectiveTerms],
        decision: Decision,
        match: Match | None,
        handoff: AnalystHandoff | None,
        unclear: bool,
        why: str,
        held: str = "",
    ) -> Finding:
        exception: ExceptionReason | None = None
        reviews = [t for t in terms_list if t.needs_review]
        if reviews:
            exception = "TERMS_NEEDS_REVIEW"
        elif handoff is not None:
            exception = handoff.exception
        elif match is None or match.unclear:
            exception = "MATCH_UNCLEAR"
        elif held:
            exception = "MATCH_UNCLEAR"
            why = (why + "; " if why else "") + held
        elif decision.finding == "no_agreement":
            exception = "NO_AGREEMENT"
        elif decision.finding == "insufficient_evidence":
            exception = "INSUFFICIENT_EVIDENCE"
        if reviews:
            why = (why + "; " if why else "") + "; ".join(
                f"{t.agreement_id}: {t.review_why}" for t in reviews
            )
        return Finding(
            deduction_id=did,
            agreement_ids=[t.agreement_id for t in terms_list],
            finding=decision.finding,
            reason=decision.reason,
            disputable_amount=float(money(decision.amount))
            if decision.finding in ("invalid", "partial")
            else 0.0,
            evidence=dedupe(decision.evidence),
            deciding_rule=decision.rule,
            deciding_file=decision.file,
            calculation=decision.calculation,
            decided_by="rules",
            unclear=unclear,
            unclear_why=why if (unclear or held) else "",
            exception=exception,
        )
