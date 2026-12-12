"""score_recovery: how likely each open dispute is to be won, and what that is worth, learned from past outcomes.

Every deduction the rules found invalid or partial has a disputable amount. What a team can plan on is
that amount times the chance the retailer accepts the dispute. This block estimates that chance from
the disputes already settled (``raw.dispute_history``, an optional input: won and lost): first for the
reason (wrong stores, duplicate, ...), shrunk towards a starting rate while there are few outcomes,
then for the retailer within that reason, shrunk towards the reason's rate. Each case says which of
the three it rests on - the starting rate (``prior``), the reason's own outcomes (``reason``) or the
retailer's (``retailer``) - and how many outcomes it saw.

With no history (always the case in judged data, and in a new deployment) every case uses the starting
rate and says so; nothing changes in any finding. The block changes no finding, amount or route,
calls no model, and works every amount out with ``Decimal``. The expected amount is a plan figure, not
a promise: a person still decides and files every dispute.
"""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict

from contract.block import Block, BlockContext, BlockResult

FindingValue = Literal[
    "valid", "invalid", "partial", "no_agreement", "insufficient_evidence"
]
ReasonValue = Literal[
    "duplicate", "outside_dates", "wrong_stores", "below_compliance", "over_fee", ""
]
RouteValue = Literal["auto_filed", "analyst", "none"]
EvidenceSource = Literal["deductions", "visits", "stores", "agreements"]
Basis = Literal["prior", "reason", "retailer"]
CENT = Decimal("0.01")
RATE = Decimal("0.0001")
ZERO = Decimal("0.00")


class Evidence(BaseModel):
    source: EvidenceSource
    id: str
    quote: str | None = None


class DeductionRecord(BaseModel):
    """The fields of DeductionRecord this block reads; others are ignored."""

    deduction_id: str
    retailer_id: str
    month: str
    date: dt.date
    agreement_ids: list[str]
    finding: FindingValue
    reason: ReasonValue
    disputable_amount: float
    route: RouteValue
    exception: str | None = None
    evidence: list[Evidence] = []


class CaseScore(BaseModel):
    deduction_id: str
    retailer_id: str
    month: str
    reason: ReasonValue
    route: RouteValue
    exception: str | None
    amount: float
    win_rate: float
    expected_amount: float
    basis: Basis
    outcomes_seen: int
    why: str
    evidence: list[Evidence]


class ReasonRate(BaseModel):
    reason: ReasonValue
    won: int
    lost: int
    prior_rate: float
    win_rate: float
    basis: Basis


class Calibration(BaseModel):
    """How well learned rates predict settled disputes, by leave-one-out squared error (Brier score)."""

    outcomes: int
    brier_learned: float
    brier_starting: float
    learned_better: bool
    used: bool


class ScoreRecoveryInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    records: list[DeductionRecord]


class ScoreRecoveryOutput(BaseModel):
    scores: list[CaseScore]
    rates: list[ReasonRate]
    outcomes_used: int = 0
    learned: bool = False
    calibration: Calibration | None = None
    amount_total: float = 0.0
    expected_total: float = 0.0
    expected_held: float = 0.0
    expected_filed: float = 0.0
    held_cases: int = 0
    summary: str = ""


class ScoreRecoverySettings(BaseModel):
    history_table: str = "raw.dispute_history"
    won_statuses: list[str] = ["won"]
    lost_statuses: list[str] = ["lost"]
    settled_statuses: list[str] = ["won", "lost", "withdrawn", "written_off"]
    prior_win_rate: float = 0.7
    prior_win_rate_by_reason: dict[str, float] = {}
    reason_strength: float = 5.0
    retailer_strength: float = 5.0
    min_outcomes: int = 3
    min_backtest_outcomes: int = 10
    require_backtest_win: bool = True
    max_evidence: int = 3


def money(value: Decimal) -> Decimal:
    return value.quantize(CENT, ROUND_HALF_UP)


def rate(value: Decimal) -> Decimal:
    return value.quantize(RATE, ROUND_HALF_UP)


class ScoreRecovery(Block[ScoreRecoveryInput, ScoreRecoveryOutput]):
    name = "score_recovery"
    input_model = ScoreRecoveryInput
    output_model = ScoreRecoveryOutput
    settings_model = ScoreRecoverySettings

    def run(
        self, inputs: ScoreRecoveryInput, ctx: BlockContext
    ) -> BlockResult[ScoreRecoveryOutput]:
        s = ScoreRecoverySettings.model_validate(ctx.settings)
        status: dict[str, str] = {}
        if s.history_table in ctx.store.tables():
            status = {
                str(r["deduction_id"]): str(r["status"])
                for r in ctx.store.query(
                    f"SELECT deduction_id, status FROM {s.history_table}"
                )
            }
        by_id = {r.deduction_id: r for r in inputs.records}
        won: dict[tuple[str, str], int] = defaultdict(
            int
        )  # (reason, retailer) -> outcomes
        lost: dict[tuple[str, str], int] = defaultdict(int)
        seen: dict[tuple[str, str], list[str]] = defaultdict(list)
        for did in sorted(status):
            r = by_id.get(did)
            if r is None or not r.reason:
                continue  # a deduction from another data set, or one with no reason to learn by
            key = (r.reason, r.retailer_id)
            if status[did] in s.won_statuses:
                won[key] += 1
            elif status[did] in s.lost_statuses:
                lost[key] += 1
            else:
                continue
            seen[key].append(did)
        outcomes = sum(won.values()) + sum(lost.values())
        won_by: dict[str, int] = defaultdict(int)
        lost_by: dict[str, int] = defaultdict(int)
        for (rs, _), v in won.items():
            won_by[rs] += v
        for (rs, _), v in lost.items():
            lost_by[rs] += v

        def prior_of(reason: str) -> Decimal:
            return Decimal(
                str(s.prior_win_rate_by_reason.get(reason, s.prior_win_rate))
            )

        k1, k2 = Decimal(str(s.reason_strength)), Decimal(str(s.retailer_strength))

        def estimate(
            reason: str, retailer: str, drop: bool | None = None
        ) -> tuple[Decimal, Basis, int, Decimal]:
            """The win rate for a case, from the counts, optionally as if one settled outcome of
            this reason and retailer (a win if `drop` is True, a loss if False) had not happened."""
            key = (reason, retailer)
            w_k, l_k = won[key], lost[key]
            w_r, l_r = won_by[reason], lost_by[reason]
            if drop is True:
                w_k, w_r = w_k - 1, w_r - 1
            elif drop is False:
                l_k, l_r = l_k - 1, l_r - 1
            p_reason = (Decimal(w_r) + prior_of(reason) * k1) / (
                Decimal(w_r + l_r) + k1
            )
            n_here = w_k + l_k
            if n_here >= s.min_outcomes:
                p = (Decimal(w_k) + p_reason * k2) / (Decimal(n_here) + k2)
                return p, "retailer", n_here, p_reason
            if w_r + l_r >= s.min_outcomes:
                return p_reason, "reason", w_r + l_r, p_reason
            return prior_of(reason), "prior", 0, p_reason

        # Does learning beat the starting rate? Predict every settled outcome with the model fitted
        # on all the others (leave one out) and compare the squared error with the flat starting
        # rate's. Learned rates are used only when they win (and there are enough outcomes to tell).
        calibration: Calibration | None = None
        if outcomes >= s.min_backtest_outcomes:
            err_model = err_prior = ZERO
            for (reason, retailer), n_won in list(won.items()) + [
                (k, 0) for k in lost if k not in won
            ]:
                for was_win, count in (
                    (True, n_won),
                    (False, lost[(reason, retailer)]),
                ):
                    for _ in range(count):
                        got = estimate(reason, retailer, drop=was_win)[0]
                        y = Decimal(1 if was_win else 0)
                        err_model += (got - y) ** 2
                        err_prior += (prior_of(reason) - y) ** 2
            b_model = err_model / Decimal(outcomes)
            b_prior = err_prior / Decimal(outcomes)
            better = b_model < b_prior
            calibration = Calibration(
                outcomes=outcomes,
                brier_learned=float(rate(b_model)),
                brier_starting=float(rate(b_prior)),
                learned_better=better,
                used=better or not s.require_backtest_win,
            )
        trusted = calibration is None or calibration.used

        reasons = sorted({r.reason for r in inputs.records if r.reason})
        rates = []
        for reason in reasons:
            p_reason = estimate(reason, "")[3]
            n_reason = won_by[reason] + lost_by[reason]
            rates.append(
                ReasonRate(
                    reason=reason,
                    won=won_by[reason],
                    lost=lost_by[reason],
                    prior_rate=float(rate(prior_of(reason))),
                    win_rate=float(rate(p_reason if trusted else prior_of(reason))),
                    basis="reason"
                    if trusted and n_reason >= s.min_outcomes
                    else "prior",
                )
            )

        scores: list[CaseScore] = []
        for r in sorted(inputs.records, key=lambda x: x.deduction_id):
            if r.finding not in ("invalid", "partial") or not r.reason:
                continue
            if status.get(r.deduction_id) in s.settled_statuses:
                continue  # already settled: nothing left to expect
            amount = Decimal(str(r.disputable_amount))
            key = (r.reason, r.retailer_id)
            p, basis, used, p_reason = estimate(r.reason, r.retailer_id)
            if not trusted:
                p, basis, used = prior_of(r.reason), "prior", 0
            p = rate(p)
            expected = money(amount * p)
            if not trusted and calibration is not None:
                why = (
                    f"The learned rates predicted {calibration.outcomes} settled disputes worse "
                    f"than the starting rate did (error {calibration.brier_learned} against "
                    f"{calibration.brier_starting}), so {p * 100:.0f}% is the starting rate."
                )
            elif basis == "prior":
                why = (
                    f"No settled disputes to learn from yet: {p * 100:.0f}% is the starting rate "
                    "for every case, set in the block's settings."
                )
            elif basis == "reason":
                why = (
                    f"{won_by[r.reason]} of {won_by[r.reason] + lost_by[r.reason]} settled "
                    f"{r.reason.replace('_', ' ')} disputes were won "
                    f"(starting rate {prior_of(r.reason) * 100:.0f}%), so {p * 100:.0f}%."
                )
            else:
                why = (
                    f"{won[key]} of {used} settled {r.reason.replace('_', ' ')} disputes with "
                    f"this retailer were won; blended with all retailers' {p_reason * 100:.0f}%, "
                    f"{p * 100:.0f}%."
                )
            scores.append(
                CaseScore(
                    deduction_id=r.deduction_id,
                    retailer_id=r.retailer_id,
                    month=r.month,
                    reason=r.reason,
                    route=r.route,
                    exception=r.exception,
                    amount=float(money(amount)),
                    win_rate=float(p),
                    expected_amount=float(expected),
                    basis=basis,
                    outcomes_seen=used,
                    why=why,
                    evidence=[
                        Evidence(source="deductions", id=r.deduction_id),
                        *[
                            Evidence(source="deductions", id=d)
                            for d in seen[key][: s.max_evidence]
                            if basis == "retailer"
                        ],
                    ],
                )
            )
        scores.sort(key=lambda c: (-c.expected_amount, c.deduction_id))
        total = sum((Decimal(str(c.amount)) for c in scores), ZERO)
        expected = sum((Decimal(str(c.expected_amount)) for c in scores), ZERO)
        held = [c for c in scores if c.route == "analyst"]
        expected_held = sum((Decimal(str(c.expected_amount)) for c in held), ZERO)
        if scores:  # a table cannot be built from no rows
            ctx.store.write(
                "kpi.recovery_scores",
                [
                    {
                        "deduction_id": c.deduction_id,
                        "retailer_id": c.retailer_id,
                        "reason": c.reason,
                        "route": c.route,
                        "amount": c.amount,
                        "win_rate": c.win_rate,
                        "expected_amount": c.expected_amount,
                        "basis": c.basis,
                    }
                    for c in scores
                ],
            )
        learned = any(c.basis != "prior" for c in scores)
        summary = (
            f"{len(scores)} open disputes worth {money(total)}: about {money(expected)} "
            f"expected ({'learned from ' + str(outcomes) + ' settled disputes' if learned else 'starting rate only, no settled disputes yet'})"
        )
        ctx.note(summary)
        return ctx.result(
            ScoreRecoveryOutput(
                scores=scores,
                rates=rates,
                outcomes_used=outcomes,
                learned=learned,
                calibration=calibration,
                amount_total=float(money(total)),
                expected_total=float(money(expected)),
                expected_held=float(money(expected_held)),
                expected_filed=float(money(expected - expected_held)),
                held_cases=len(held),
                summary=summary,
            )
        )
