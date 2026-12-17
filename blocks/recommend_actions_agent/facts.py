"""The facts a recommendation may rest on: rows of the run's own tables, written out as text.

Code reads them, so every figure in a fact is a figure the run computed. Each known table has
a few questions worth asking (the best promotion to extend, the retailer with most to claim),
and each question carries the plain action the rules suggest when no model is available.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal

Priority = Literal["high", "medium", "low"]

MONEY = re.compile(
    r"(amount|revenue|fee|value|price|margin|worth|cost|range_low|range_high)", re.I
)
NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
IDENT = re.compile(r"\b[A-Z]{1,3}\d{2,}(?:-[A-Z0-9]+)?\b")


@dataclass(frozen=True)
class Question:
    """One thing to ask a known table, and what the rules suggest for its first row."""

    table: str
    title: str
    sql: str
    action: str = ""  # "" = a fact for context, with no suggestion of its own
    why: str = ""
    priority: Priority = "medium"


QUESTIONS: tuple[Question, ...] = (
    Question(
        "kpi.recovery_scores",
        "Open disputes by retailer, by expected recovery",
        "SELECT retailer_id, count(*) AS disputes, sum(amount) AS amount, "
        "sum(expected_amount) AS expected_amount FROM kpi.recovery_scores "
        "GROUP BY 1 ORDER BY 4 DESC, 1",
        "Work the open disputes with retailer {retailer_id} first.",
        "Its {disputes} open disputes have the highest expected recovery: {expected_amount}.",
        "high",
    ),
    Question(
        "kpi.recovery_forecast",
        "Cases held for the analyst, by reason",
        "SELECT held_because, count(*) AS cases, sum(expected_amount) AS expected_amount "
        "FROM kpi.recovery_forecast GROUP BY 1 ORDER BY 3 DESC, 1",
        "Clear the cases held because of {held_because} first.",
        "They are {cases} cases with {expected_amount} of expected recovery.",
        "high",
    ),
    Question(
        "kpi.recovery_forecast",
        "Held cases with the highest expected recovery",
        "SELECT deduction_id, retailer_id, held_because, confidence, expected_amount "
        "FROM kpi.recovery_forecast ORDER BY expected_amount DESC, 1",
        "Review case {deduction_id} of retailer {retailer_id} next.",
        "It has the highest expected recovery of the held cases: {expected_amount}.",
        "high",
    ),
    Question(
        "kpi.dispute_ledger",
        "Filed and queued deductions by reason",
        "SELECT status, coalesce(nullif(reason, ''), finding) AS reason, count(*) AS deductions, "
        "sum(amount) AS amount FROM kpi.dispute_ledger GROUP BY 1, 2 ORDER BY 4 DESC, 1, 2",
        "Follow up the {status} deductions for {reason} first.",
        "They hold the largest amount in the ledger: {amount} over {deductions} deductions.",
    ),
    Question(
        "kpi.promo_roi",
        "Promotions that earned back their fee",
        "SELECT agreement_id, retailer_id, mechanic, roi_pct, fee_paid, incremental_margin, "
        "confidence FROM kpi.promo_roi WHERE recommendation = 'extend' "
        "ORDER BY incremental_margin DESC, 1",
        "Discuss extending promotion {agreement_id} with retailer {retailer_id}.",
        "It returned {roi_pct} on {fee_paid} of fees, with {confidence} confidence.",
    ),
    Question(
        "kpi.promo_roi",
        "Promotions that did not earn back their fee",
        "SELECT agreement_id, retailer_id, mechanic, roi_pct, fee_paid, confidence "
        "FROM kpi.promo_roi WHERE recommendation = 'renegotiate' ORDER BY fee_paid DESC, 1",
        "Renegotiate promotion {agreement_id} with retailer {retailer_id}.",
        "It returned {roi_pct} on {fee_paid} of fees, with {confidence} confidence.",
        "high",
    ),
    Question(
        "kpi.promo_roi",
        "Promotions losing sales to poor execution",
        "SELECT agreement_id, retailer_id, mechanic, compliance_pct, missed_revenue "
        "FROM kpi.promo_roi WHERE missed_revenue > 0 ORDER BY missed_revenue DESC, 1",
        "Fix the store execution of promotion {agreement_id} with retailer {retailer_id}.",
        "Compliance is {compliance_pct} and the missed revenue is {missed_revenue}.",
        "high",
    ),
    Question(
        "kpi.deduction_anomalies",
        "Retailer months that look unusual",
        "SELECT retailer_id, month, kind, flagged, deductions, rate_pct, baseline_rate_pct, "
        "amount_at_stake FROM kpi.deduction_anomalies ORDER BY amount_at_stake DESC, 1, 2",
        "Raise the {month} deductions with retailer {retailer_id}.",
        "That month is unusual against its own history, with {amount_at_stake} at stake.",
        "high",
    ),
    Question(
        "kpi.store_visit_plan",
        "Agreements with too few store visits",
        "SELECT agreement_id, retailer_id, stores_in_scope, visits_needed, held_cases, "
        "fee_exposed_per_month FROM kpi.store_visit_plan "
        "ORDER BY fee_exposed_per_month DESC, 1",
        "Plan {visits_needed} more store visits a month for agreement {agreement_id}.",
        "{fee_exposed_per_month} of monthly fee cannot be checked while visits are too few.",
    ),
    Question(
        "kpi.agreement_month_compliance",
        "Agreements most often below their compliance threshold",
        "SELECT agreement_id, count(*) AS months_checked, "
        "sum(CASE WHEN compliance_rate * 100 < threshold_pct THEN 1 ELSE 0 END) AS months_below "
        "FROM kpi.agreement_month_compliance WHERE enough_visits GROUP BY 1 "
        "HAVING sum(CASE WHEN compliance_rate * 100 < threshold_pct THEN 1 ELSE 0 END) > 0 "
        "ORDER BY 3 DESC, 1",
        "Agree a store execution plan for agreement {agreement_id}.",
        "It was below its threshold in {months_below} of {months_checked} checked months.",
        "high",
    ),
    Question(
        "kpi.store_month_compliance",
        "Stores that most often did not comply",
        "SELECT store_id, count(*) AS months_checked, "
        "sum(CASE WHEN complies THEN 0 ELSE 1 END) AS months_missed "
        "FROM kpi.store_month_compliance GROUP BY 1 "
        "HAVING sum(CASE WHEN complies THEN 0 ELSE 1 END) > 0 ORDER BY 3 DESC, 1",
        "Visit store {store_id} and fix the promotion setup there.",
        "It did not comply in {months_missed} of {months_checked} store months.",
    ),
    Question(
        "kpi.promo_reorder",
        "Largest reorders for promotions proposed for extension",
        "SELECT agreement_id, product_id, reorder_units, value, urgent "
        "FROM kpi.promo_reorder ORDER BY urgent DESC, value DESC, 1, 2",
        "Plan the reorder of {product_id} for promotion {agreement_id}.",
        "The plan is {reorder_units} units worth {value}; check the stock on hand first.",
    ),
    Question(
        "kpi.promo_sales_lift",
        "Promotions with the highest average sales lift",
        "SELECT agreement_id, count(lift_pct) AS weeks, avg(lift_pct) AS lift_pct "
        "FROM kpi.promo_sales_lift WHERE lift_pct IS NOT NULL GROUP BY 1 "
        "ORDER BY 3 DESC, 1",
        "Use promotion {agreement_id} as an example for the next one.",
        "It has the highest average weekly lift: {lift_pct} over {weeks} weeks.",
        "low",
    ),
    Question(
        "clean.deductions",
        "Deducted amount by retailer",
        "SELECT retailer_id, count(*) AS deductions, sum(amount) AS amount "
        "FROM clean.deductions GROUP BY 1 ORDER BY 3 DESC, 1",
        "Start the next deduction review with retailer {retailer_id}.",
        "It deducted the most: {amount} over {deductions} deductions.",
    ),
    Question(
        "clean.visits",
        "Out-of-stock visits by month",
        "SELECT month, count(*) AS visits, "
        "avg(CASE WHEN out_of_stock THEN 100.0 ELSE 0 END) AS out_of_stock_pct "
        "FROM clean.visits GROUP BY 1 ORDER BY 3 DESC, 1",
        "Check supply for the promoted products against the {month} visits.",
        "It is the month with the highest out-of-stock rate: {out_of_stock_pct} of {visits} visits.",
    ),
    Question(
        "clean.stores",
        "Stores by retailer",
        "SELECT retailer_id, count(*) AS stores FROM clean.stores GROUP BY 1 ORDER BY 2 DESC, 1",
    ),
)

# Good practice that holds whatever the data says. Shown as general advice, never as a finding.
GENERAL: dict[str, tuple[tuple[str, str], ...]] = {
    "kpi.recovery_forecast": (
        (
            "Give every held case an owner and a date to decide by.",
            "Disputes get harder to win as they age, and an unowned case is rarely decided.",
        ),
    ),
    "kpi.dispute_ledger": (
        (
            "Record how each dispute ended as soon as the retailer answers.",
            "Won and lost outcomes are what later recovery estimates can learn from.",
        ),
    ),
    "kpi.promo_roi": (
        (
            "Agree how success will be measured before a promotion starts.",
            "A shared measure makes it easier to extend or renegotiate on facts.",
        ),
    ),
    "kpi.store_visit_plan": (
        (
            "Spread store visits over the month instead of doing them in one week.",
            "Visits across the month show whether the promotion stayed up.",
        ),
    ),
    "kpi.store_month_compliance": (
        (
            "Ask reps to photograph the display or price tag on each visit.",
            "A dated photo is stronger evidence than a checkbox when a retailer disagrees.",
        ),
    ),
    "clean.deductions": (
        (
            "Ask retailers to quote the agreement id or promo code on each deduction.",
            "A clear reference is matched at once and leaves less to argue about.",
        ),
    ),
    "clean.sales_weekly": (
        (
            "Compare each promotion with a similar period that had no promotion.",
            "Without a fair comparison, normal demand can look like promotion lift.",
        ),
    ),
    "": (
        (
            "Review this area's figures with the account team every month.",
            "A regular review catches a problem while it can still be corrected.",
        ),
        (
            "Write down what was decided and check the result at the next review.",
            "It shows which actions worked, so the good ones can be repeated.",
        ),
    ),
}


def inr(value: Any) -> str:
    """₹ with Indian digit grouping (₹1,23,456), whole rupees."""
    n = int(Decimal(str(value)).quantize(Decimal("1"), ROUND_HALF_UP))
    digits = str(abs(n))
    head, tail = digits[:-3], digits[-3:]
    groups = re.findall(r"\d{1,2}(?=(?:\d{2})*$)", head) if head else []
    return ("-" if n < 0 else "") + "₹" + ",".join([*groups, tail])


def shown(column: str, value: Any) -> str:
    """One value as a person reads it. The model sees this text, so it quotes rounded figures."""
    if value is None:
        return "none"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, int | float | Decimal):
        if column.endswith("_pct"):
            return f"{round(float(value), 1):g}%"
        if MONEY.search(column):
            return inr(value)
        return f"{round(float(value), 2):.2f}".rstrip("0").rstrip(".")
    if isinstance(value, dt.datetime | dt.date):
        return value.isoformat()[:10]
    text = str(value)
    if "_" in text and not re.search(
        r"\d", text
    ):  # a code such as INSUFFICIENT_EVIDENCE
        return text.replace("_", " ").lower()
    return text


def fact_text(title: str, row: dict[str, Any]) -> str:
    cells = [f"{k.replace('_', ' ')} {shown(k, v)}" for k, v in row.items()]
    return f"{title}: {', '.join(cells)}"


def numbers_in(text: str) -> set[str]:
    return {m.group(0).replace(",", "").rstrip(".") for m in NUMBER.finditer(text)}


def idents_in(text: str) -> set[str]:
    return set(IDENT.findall(text))
