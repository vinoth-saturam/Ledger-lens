"""review_unclear_cases: a capped agent for the cases the rules could not settle.

The agent only reads. For each unclear finding it proposes corrected inputs: a settled
match (chosen from the candidates, with a quote from the reference text) or store
overrides (one per unclear note, with the visit and a quote from its note). It cannot
set a finding, an amount or a route; its answer has no field for them. Code checks every
proposal; a proposal that fails, a step cap, a model error, the per-run cap or a missing
model all become an analyst handoff, which later steps never auto-file. The rules then
run again on the corrected inputs.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from contract.agent import Agent
from contract.block import Block, BlockContext, BlockResult
from contract.graph import Graph, GraphFile

from .context import CompactingModel, DeadlineModel, dossier
from .tools import CallGuard, Policy, Scope, build_tools

EvidenceSource = Literal["deductions", "visits", "stores", "agreements"]
MatchMethod = Literal[
    "named_id", "named_code", "fuzzy", "fit", "model", "agent", "none"
]
HandoffReason = Literal[
    "AGENT_CAP", "AGENT_UNDECIDED", "MODEL_ERROR", "MATCH_UNCLEAR", "TERMS_NEEDS_REVIEW"
]
MAX_NAMED = 2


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


class FindingRef(BaseModel):
    """The fields of Finding the agent step reads; others are ignored."""

    deduction_id: str
    agreement_ids: list[str] = Field(default_factory=list)
    unclear: bool = False
    unclear_why: str = ""
    exception: str | None = None


class AgreementView(BaseModel):
    """The fields of EffectiveTerms the agent may read; others are ignored."""

    agreement_id: str
    retailer_id: str
    promo_code: str = ""
    mechanic: str = ""
    start: dt.date
    end: dt.date
    stores: list[str] = Field(default_factory=list)
    cluster: str | None = None
    products: list[str] = Field(default_factory=list)
    monthly_fee: float = 0.0
    threshold_pct: float = 0.0
    shelf_share_pct: float | None = None
    source_file: dict[str, str] = Field(default_factory=dict)
    quotes: dict[str, str] = Field(default_factory=dict)
    amendments: list[str] = Field(default_factory=list)
    needs_review: bool = False


class StoreOverride(BaseModel):
    agreement_id: str
    month: str
    store_id: str
    complies: bool
    why: str
    evidence: list[Evidence]


class AnalystHandoff(BaseModel):
    deduction_id: str
    exception: HandoffReason
    why: str
    evidence: list[Evidence] = Field(default_factory=list)


class ReviewUnclearCasesInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    findings: list[FindingRef]
    matches: list[Match]
    agreements: list[AgreementView]
    graph: GraphFile


class ReviewUnclearCasesOutput(BaseModel):
    matches: list[Match]
    store_overrides: list[StoreOverride]
    resolved: list[str]
    handoffs: list[AnalystHandoff]
    capped: int = 0
    fallbacks: int = 0
    budget_stops: int = 0
    unclear: int = 0
    asked: int = 0
    blocked_calls: int = 0
    summary: str = ""


class ReviewUnclearCasesSettings(BaseModel):
    max_agent_cases: int = 40
    max_steps: int = 8
    max_rows: int = 25
    permissions: bool = True
    context_mode: Literal["ondemand", "compact", "upfront"] = "ondemand"
    keep_results: int = 2
    summary_chars: int = 240
    max_seconds: float = 120.0
    guardrails: bool = True


class OverrideProposal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    agreement_id: str
    store_id: str
    complies: bool
    visit_id: str
    quote: str
    why: str = ""


class CaseAnswer(BaseModel):
    """What the agent may say. There is deliberately no finding or amount field."""

    model_config = ConfigDict(extra="forbid")
    decision: Literal["resolve", "handoff"]
    reason: str
    agreement_ids: list[str] = Field(default_factory=list)
    quote: str = ""
    overrides: list[OverrideProposal] = Field(default_factory=list)


def norm(text: str) -> str:
    return " ".join(text.split()).lower()


def in_text(quote: str, text: str) -> bool:
    return bool(quote.strip()) and norm(quote) in norm(text)


class Proposal(BaseModel):
    match: Match | None = None
    overrides: list[StoreOverride] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


def check_answer(
    answer: CaseAnswer,
    match: Match | None,
    row: dict[str, Any],
    ctx: BlockContext,
) -> Proposal:
    """Turn an answer into corrected inputs, or into reasons it cannot be used."""
    errors: list[str] = []
    need_match = match is None or match.unclear
    new_match: Match | None = None
    reference = str(row["reference_text"])
    did = str(row["deduction_id"])
    month = str(row["month"])
    if need_match:
        ids = sorted(set(answer.agreement_ids))
        candidates = match.candidates if match else []
        if not ids:
            errors.append("the match is unclear and no agreement was chosen")
        if len(ids) > MAX_NAMED:
            errors.append(f"more than {MAX_NAMED} agreements chosen")
        if set(ids) - set(candidates):
            errors.append(f"{sorted(set(ids) - set(candidates))} are not candidates")
        if ids and not in_text(answer.quote, reference):
            errors.append("the quote is not a piece of the reference text")
        if match is not None and not errors:
            new_match = match.model_copy(
                update={
                    "agreement_ids": ids,
                    "method": "agent",
                    "score": 0.6,
                    "unclear": False,
                    "evidence": [
                        *match.evidence,
                        Evidence(
                            source="deductions", id=did, quote=answer.quote.strip()
                        ),
                        *(Evidence(source="agreements", id=a) for a in ids),
                    ],
                }
            )
    else:
        assert match is not None
        ids = sorted(match.agreement_ids)
        if answer.agreement_ids:
            errors.append("the match is already settled; do not change it")
    needed: set[tuple[str, str, str]] = set()
    if ids and not errors:
        marks = ", ".join("?" for _ in ids)
        for r in ctx.store.query(
            "SELECT agreement_id, month, store_id FROM kpi.store_month_compliance "
            f"WHERE agreement_id IN ({marks}) AND month = ? AND visits > 0 "
            "AND note_unclear",
            [*ids, month],
        ):
            needed.add((str(r["agreement_id"]), str(r["month"]), str(r["store_id"])))
    overrides: list[StoreOverride] = []
    given: set[tuple[str, str, str]] = set()
    for o in answer.overrides:
        key = (o.agreement_id, month, o.store_id)
        notes = ctx.store.query(
            "SELECT rep_notes FROM clean.visits "
            "WHERE visit_id = ? AND store_id = ? AND month = ?",
            [o.visit_id, o.store_id, month],
        )
        if key not in needed:
            errors.append(f"{key} is not an unclear store-month of this case")
        elif key in given:
            errors.append(f"{key} was given twice")
        elif not notes or not in_text(o.quote, str(notes[0]["rep_notes"] or "")):
            errors.append(f"the quote is not in the note of visit {o.visit_id}")
        else:
            given.add(key)
            overrides.append(
                StoreOverride(
                    agreement_id=o.agreement_id,
                    month=month,
                    store_id=o.store_id,
                    complies=o.complies,
                    why=o.why or answer.reason,
                    evidence=[
                        Evidence(source="visits", id=o.visit_id, quote=o.quote.strip())
                    ],
                )
            )
    if not errors and needed - given:
        errors.append(
            f"unclear store-months without an override: {sorted(needed - given)}"
        )
    if not errors and new_match is None and not overrides:
        errors.append("nothing was corrected")
    return Proposal(match=new_match, overrides=overrides, errors=errors)


class ReviewUnclearCases(Block[ReviewUnclearCasesInput, ReviewUnclearCasesOutput]):
    name = "review_unclear_cases"
    input_model = ReviewUnclearCasesInput
    output_model = ReviewUnclearCasesOutput
    settings_model = ReviewUnclearCasesSettings

    def run(
        self, inputs: ReviewUnclearCasesInput, ctx: BlockContext
    ) -> BlockResult[ReviewUnclearCasesOutput]:
        settings = ReviewUnclearCasesSettings.model_validate(ctx.settings)
        matches = {m.deduction_id: m for m in inputs.matches}
        unclear = sorted(
            (f for f in inputs.findings if f.unclear), key=lambda f: f.deduction_id
        )
        handoffs: list[AnalystHandoff] = []
        store_overrides: list[StoreOverride] = []
        resolved: list[str] = []
        capped = fallbacks = asked = blocked_calls = budget_stops = 0

        def hand_off(did: str, why_code: HandoffReason, why: str) -> None:
            handoffs.append(
                AnalystHandoff(
                    deduction_id=did,
                    exception=why_code,
                    why=why,
                    evidence=[Evidence(source="deductions", id=did)],
                )
            )
            ctx.decide(did, f"handoff {why_code}", why)

        sendable: list[FindingRef] = []
        for f in unclear:
            if f.exception == "TERMS_NEEDS_REVIEW":
                hand_off(
                    f.deduction_id,
                    "TERMS_NEEDS_REVIEW",
                    "an agreement file could not be read fully; the analyst reads it",
                )
            else:
                sendable.append(f)
        cases, over = (
            sendable[: settings.max_agent_cases],
            sendable[settings.max_agent_cases :],
        )
        for f in over:
            capped += 1
            hand_off(
                f.deduction_id,
                "AGENT_CAP",
                f"more than {settings.max_agent_cases} unclear cases in this run",
            )
        if cases and ctx.model is None:
            for f in cases:
                fallbacks += 1
                hand_off(f.deduction_id, "MODEL_ERROR", "no model configured")
            cases = []
        if cases:
            assert ctx.model is not None
            system = Path(__file__).with_name("prompt.md").read_text(encoding="utf-8")
            views = {
                a.agreement_id: a.model_dump(mode="json") for a in inputs.agreements
            }
            graph = Graph(inputs.graph)
            rows = {
                str(r["deduction_id"]): r
                for r in ctx.store.query(
                    "SELECT deduction_id, retailer_id, month, period_start, "
                    "stores_cited, reference_text FROM clean.deductions"
                )
            }
            for f in cases:
                did = f.deduction_id
                row = rows.get(did)
                if row is None:
                    hand_off(
                        did, "AGENT_UNDECIDED", "the deduction is not in the store"
                    )
                    continue
                asked += 1
                guard = CallGuard()
                policy = Policy(
                    case_scope(f, matches.get(did), row, ctx),
                    ctx.store,
                    enabled=settings.permissions,
                )
                tools = build_tools(
                    ctx.store,
                    views,
                    graph,
                    guard,
                    max_rows=settings.max_rows,
                    policy=policy,
                    guardrails=settings.guardrails,
                )
                brief = case_text(f, matches.get(did), row, ctx)
                if settings.context_mode == "upfront":
                    brief += "\n\nFull case file:\n" + dossier(tools, policy.scope, did)
                model = (
                    CompactingModel(
                        ctx.model,
                        keep=settings.keep_results,
                        chars=settings.summary_chars,
                    )
                    if settings.context_mode == "compact"
                    else ctx.model
                )
                timed = DeadlineModel(model, seconds=settings.max_seconds)
                agent: Agent[CaseAnswer] = Agent(
                    timed,
                    system=system,
                    tools=tools,
                    answer_model=CaseAnswer,
                    max_steps=settings.max_steps,
                )
                run = agent.run(brief)
                blocked_calls += len(policy.blocked)
                for line in policy.blocked:
                    ctx.decide(did, "call blocked", line[:300])
                for s in run.transcript:
                    ctx.decide(did, f"step {s.step}: {s.tool}", s.thought[:200])
                if run.answer is None:
                    if run.stop_reason == "step_cap":
                        hand_off(
                            did,
                            "AGENT_UNDECIDED",
                            f"the agent used all {settings.max_steps} steps without an answer",
                        )
                    elif timed.expired:
                        hand_off(
                            did,
                            "AGENT_UNDECIDED",
                            f"the case passed its {settings.max_seconds:.0f} s limit",
                        )
                    else:
                        fallbacks += 1
                        budget_stops += run.stop_reason == "budget"
                        hand_off(did, "MODEL_ERROR", run.error or run.stop_reason)
                    continue
                if run.answer.decision == "handoff":
                    hand_off(did, "AGENT_UNDECIDED", run.answer.reason)
                    continue
                proposal = check_answer(run.answer, matches.get(did), row, ctx)
                if proposal.errors:
                    hand_off(
                        did,
                        "AGENT_UNDECIDED",
                        "the proposal was rejected: " + "; ".join(proposal.errors),
                    )
                    continue
                if proposal.match is not None:
                    matches[did] = proposal.match
                store_overrides.extend(proposal.overrides)
                resolved.append(did)
                ctx.decide(did, "resolved", run.answer.reason)
        summary = (
            f"{len(unclear)} unclear cases: {len(resolved)} settled by the agent, "
            f"{len(handoffs)} handed to the analyst "
            f"({capped} over the cap, {fallbacks} model fallbacks, "
            f"{budget_stops} of them from the model budget); "
            f"{blocked_calls} out-of-scope tool calls blocked"
        )
        ctx.note(summary)
        return ctx.result(
            ReviewUnclearCasesOutput(
                matches=[matches[m.deduction_id] for m in inputs.matches],
                store_overrides=store_overrides,
                resolved=resolved,
                handoffs=handoffs,
                capped=capped,
                fallbacks=fallbacks,
                budget_stops=budget_stops,
                unclear=len(unclear),
                asked=asked,
                blocked_calls=blocked_calls,
                summary=summary,
            )
        )


def case_scope(
    f: FindingRef, match: Match | None, row: dict[str, Any], ctx: BlockContext
) -> Scope:
    """The agreements and stores one case may read: its candidates or settled match."""
    ids: set[str] = set(f.agreement_ids)
    if match is not None:
        ids |= set(match.candidates if match.unclear else match.agreement_ids)
        ids |= set(match.agreement_ids)
    stores = {s for s in str(row["stores_cited"] or "").split("|") if s}
    if ids:
        marks = ", ".join("?" for _ in ids)
        for r in ctx.store.query(
            "SELECT DISTINCT store_id FROM kpi.store_month_compliance "
            f"WHERE month = ? AND agreement_id IN ({marks})",
            [row["month"], *sorted(ids)],
        ):
            stores.add(str(r["store_id"]))
    return Scope(
        str(row["retailer_id"]), str(row["month"]), frozenset(ids), frozenset(stores)
    )


def case_text(
    f: FindingRef, match: Match | None, row: dict[str, Any], ctx: BlockContext
) -> str:
    unclear_match = match is None or match.unclear
    ids = list(match.candidates if match and unclear_match else f.agreement_ids)
    notes = (
        ctx.store.query(
            "SELECT agreement_id, month, store_id FROM kpi.store_month_compliance "
            "WHERE month = ? AND visits > 0 AND note_unclear AND agreement_id IN ("
            + ", ".join("?" for _ in ids)
            + ") ORDER BY agreement_id, store_id",
            [row["month"], *ids],
        )
        if ids
        else []
    )
    lines = [
        f"Deduction {f.deduction_id} (retailer {row['retailer_id']}, "
        f"month {row['month']}).",
        f"Why it is unclear: {f.unclear_why}",
        f"Cited stores: {row['stores_cited']}",
    ]
    if unclear_match:
        lines.append(f"Match candidates: {ids}")
    if notes:
        lines.append(
            "Unclear note store-months (each chosen agreement needs an override for "
            "its own): "
            + ", ".join(
                f"{n['agreement_id']}/{n['month']}/{n['store_id']}" for n in notes
            )
        )
    lines.append(f"<reference>\n{row['reference_text']}\n</reference>")
    return "\n".join(lines)
