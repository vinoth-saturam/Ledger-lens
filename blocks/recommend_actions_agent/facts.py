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
# What a recommendation does for the return the business gets on its promotion money
Goal = Literal[
    "recover_money", "earn_more", "cut_spend", "fix_execution", "strengthen_proof"
]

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
    goal: Goal = "recover_money"
    impact: str = ""  # what acting on it does for the business


@dataclass(frozen=True)
class Total:
    """The headline figures of one table, worked out the way its report does, and one sentence
    that reads them."""

    table: str
    title: str
    sql: str
    says: str


# Return on fees, as the Promotion ROI report works it out: only agreements with enough data count
ROI = "100.0 * (sum(incremental_margin) - sum(fee_paid)) / nullif(sum(fee_paid), 0) AS roi_pct"
MEASURED = "FROM kpi.promo_roi WHERE recommendation <> 'not_enough_data'"

TOTALS: tuple[Total, ...] = (
    Total(
        "kpi.promo_roi",
        "All promotions measured",
        f"SELECT count(*) AS agreements, sum(fee_paid) AS fee_paid, {ROI}, "
        "sum(incremental_revenue) AS incremental_revenue, "
        f"sum(missed_revenue) AS missed_revenue {MEASURED} HAVING count(*) > 0",
        "Promotion fees of {fee_paid} returned {roi_pct}, and poor store execution missed "
        "{missed_revenue} of sales.",
    ),
    Total(
        "kpi.promo_roi",
        "Promotions that cost more than they returned",
        "SELECT count(*) AS agreements, sum(fee_paid) AS fee_paid, "
        "sum(fee_paid - incremental_margin) AS fee_not_earned_back "
        f"{MEASURED} AND incremental_margin < fee_paid HAVING count(*) > 0",
        "{agreements} promotions did not earn back their fee; {fee_not_earned_back} was lost "
        "on them.",
    ),
    Total(
        "kpi.promo_pass_through",
        "All price-cut agreements",
        "SELECT count(*) AS agreements, sum(fee_paid) AS fee_paid, "
        "100.0 * (sum(fee_paid) - sum(not_passed_on_amount)) / nullif(sum(fee_paid), 0) "
        "AS reached_shoppers_pct, sum(not_passed_on_amount) AS not_passed_on_amount, "
        "sum(gap_beyond_disputes_amount) AS not_passed_on_beyond_disputes_amount, "
        "sum(CASE WHEN not_passed_on_amount > 0 THEN 1 ELSE 0 END) AS fell_short "
        "FROM kpi.promo_pass_through WHERE suggestion <> 'not_enough_data' HAVING count(*) > 0",
        "Of {fee_paid} paid for price cuts, {reached_shoppers_pct} reached shoppers. "
        "{not_passed_on_amount} was not passed on, {not_passed_on_beyond_disputes_amount} of it "
        "in months no dispute can claim.",
    ),
    Total(
        "kpi.recovery_scores",
        "All open disputes",
        "SELECT count(*) AS disputes, sum(amount) AS amount, "
        "sum(expected_amount) AS expected_amount FROM kpi.recovery_scores HAVING count(*) > 0",
        "{disputes} open disputes are worth {amount}, with {expected_amount} expected back.",
    ),
    Total(
        "kpi.recovery_forecast",
        "All held cases",
        "SELECT count(*) AS cases, sum(amount_deducted) AS amount_deducted, "
        "sum(expected_amount) AS expected_amount, sum(range_high) AS highest_possible_amount "
        "FROM kpi.recovery_forecast HAVING count(*) > 0",
        "{cases} held cases took {amount_deducted}; {expected_amount} of it is expected back.",
    ),
    Total(
        "kpi.dispute_ledger",
        "Filed automatically",
        "SELECT count(*) AS disputes, sum(amount) AS disputable_amount "
        "FROM kpi.dispute_ledger WHERE status = 'filed' HAVING count(*) > 0",
        "{disputes} disputes worth {disputable_amount} are within the filing limit.",
    ),
    Total(
        "kpi.dispute_ledger",
        "Waiting in the analyst queue",
        "SELECT count(*) AS cases, sum(amount) AS disputable_amount "
        "FROM kpi.dispute_ledger WHERE status = 'queued' HAVING count(*) > 0",
        "{cases} cases wait for the analyst, with {disputable_amount} already found disputable.",
    ),
    Total(
        "kpi.deduction_anomalies",
        "All unusual retailer months",
        "SELECT count(*) AS retailer_months, sum(amount_at_stake) AS amount_at_stake "
        "FROM kpi.deduction_anomalies HAVING count(*) > 0",
        "{retailer_months} unusual retailer months put {amount_at_stake} at stake.",
    ),
    Total(
        "kpi.store_visit_plan",
        "All agreements with too few visits",
        "SELECT count(*) AS agreements, sum(visits_needed) AS visits_needed, "
        "sum(held_amount) AS held_amount, sum(fee_exposed_per_month) AS fee_exposed_per_month "
        "FROM kpi.store_visit_plan HAVING count(*) > 0",
        "{agreements} agreements have too few visits, so {fee_exposed_per_month} of fee a month "
        "cannot be checked.",
    ),
    Total(
        "kpi.agreement_month_compliance",
        "All agreement months",
        "SELECT count(*) AS agreement_months, sum(CASE WHEN enough_visits AND "
        "compliance_rate * 100 < threshold_pct THEN 1 ELSE 0 END) AS below_threshold, "
        "sum(CASE WHEN enough_visits THEN 0 ELSE 1 END) AS not_enough_visits, "
        "100.0 * sum(stores_complying) / nullif(sum(stores_visited), 0) AS store_compliance_pct "
        "FROM kpi.agreement_month_compliance HAVING count(*) > 0",
        "Stores ran the promotion as agreed in {store_compliance_pct} of store checks; "
        "{below_threshold} of {agreement_months} agreement months fell below the threshold.",
    ),
    Total(
        "kpi.promo_reorder",
        "The whole reorder plan, an upper bound because promotions can overlap",
        "SELECT count(DISTINCT agreement_id) AS promotions, sum(reorder_units) AS units, "
        "sum(value) AS value FROM kpi.promo_reorder HAVING count(*) > 0",
        "{promotions} promotions need a reorder of up to {units} units, worth up to {value}.",
    ),
    Total(
        "clean.deductions",
        "All deductions",
        "SELECT count(*) AS deductions, count(DISTINCT retailer_id) AS retailers, "
        "sum(amount) AS amount FROM clean.deductions HAVING count(*) > 0",
        "{retailers} retailers deducted {amount} over {deductions} deductions.",
    ),
    Total(
        "clean.sales_weekly",
        "All sales",
        "SELECT sum(units) AS units, sum(units * price) AS revenue "
        "FROM clean.sales_weekly HAVING count(*) > 0",
        "{units} units were sold for {revenue}.",
    ),
    Total(
        "clean.visits",
        "All store visits",
        "SELECT count(*) AS visits, count(DISTINCT store_id) AS stores, "
        "avg(CASE WHEN out_of_stock THEN 100.0 ELSE 0 END) AS out_of_stock_pct "
        "FROM clean.visits HAVING count(*) > 0",
        "{visits} visits to {stores} stores found the product out of stock on "
        "{out_of_stock_pct} of them.",
    ),
)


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
        goal="recover_money",
        impact="Money won back here goes straight to margin: {expected_amount} is expected.",
    ),
    Question(
        "kpi.recovery_forecast",
        "Cases held for the analyst, by reason",
        "SELECT held_because, count(*) AS cases, sum(expected_amount) AS expected_amount "
        "FROM kpi.recovery_forecast GROUP BY 1 ORDER BY 3 DESC, 1",
        "Clear the cases held because of {held_because} first.",
        "They are {cases} cases with {expected_amount} of expected recovery.",
        "high",
        goal="recover_money",
        impact="Deciding them can bring back about {expected_amount}.",
    ),
    Question(
        "kpi.recovery_forecast",
        "Held cases with the highest expected recovery",
        "SELECT deduction_id, retailer_id, held_because, confidence, expected_amount "
        "FROM kpi.recovery_forecast ORDER BY expected_amount DESC, 1",
        "Review case {deduction_id} of retailer {retailer_id} next.",
        "It has the highest expected recovery of the held cases: {expected_amount}.",
        "high",
        goal="recover_money",
        impact="It can bring back about {expected_amount}.",
    ),
    Question(
        "kpi.dispute_ledger",
        "Filed and queued deductions by reason",
        "SELECT status, coalesce(nullif(reason, ''), finding) AS reason, count(*) AS deductions, "
        "sum(amount) AS amount FROM kpi.dispute_ledger GROUP BY 1, 2 ORDER BY 4 DESC, 1, 2",
        "Follow up the {status} deductions for {reason} first.",
        "They hold the largest amount in the ledger: {amount} over {deductions} deductions.",
        goal="recover_money",
        impact="It is the largest block of promotion money to win back: {amount}.",
    ),
    Question(
        "kpi.promo_roi",
        "Return on fees by mechanic, lowest first",
        f"SELECT mechanic, count(*) AS agreements, sum(fee_paid) AS fee_paid, {ROI} "
        f"{MEASURED} GROUP BY 1 ORDER BY 4, 1",
    ),
    Question(
        "kpi.promo_roi",
        "Return on fees by retailer, lowest first",
        f"SELECT retailer_id, count(*) AS agreements, sum(fee_paid) AS fee_paid, {ROI} "
        f"{MEASURED} GROUP BY 1 ORDER BY 4, 1",
    ),
    Question(
        "clean.sales_weekly",
        "Products with the highest sales",
        "SELECT product_id, sum(units) AS units, sum(units * price) AS revenue "
        "FROM clean.sales_weekly GROUP BY 1 ORDER BY 3 DESC, 1",
        "Protect the supply of product {product_id} during promotions.",
        "It sells the most: {revenue} over {units} units.",
        goal="earn_more",
        impact="It carries the most revenue, so an empty shelf costs the most here.",
    ),
    Question(
        "kpi.promo_roi",
        "Promotions that earned back their fee",
        "SELECT agreement_id, retailer_id, mechanic, roi_pct, fee_paid, incremental_margin, "
        "confidence FROM kpi.promo_roi WHERE recommendation = 'extend' "
        "ORDER BY incremental_margin DESC, 1",
        "Discuss extending promotion {agreement_id} with retailer {retailer_id}.",
        "It returned {roi_pct} on {fee_paid} of fees, with {confidence} confidence.",
        goal="earn_more",
        impact="The same fee would go to a promotion that already brought {incremental_margin} more.",
    ),
    Question(
        "kpi.promo_roi",
        "Promotions that did not earn back their fee",
        "SELECT agreement_id, retailer_id, mechanic, roi_pct, fee_paid, confidence "
        "FROM kpi.promo_roi WHERE recommendation = 'renegotiate' ORDER BY fee_paid DESC, 1",
        "Renegotiate promotion {agreement_id} with retailer {retailer_id}.",
        "It returned {roi_pct} on {fee_paid} of fees, with {confidence} confidence.",
        "high",
        goal="cut_spend",
        impact="A lower fee, or none, stops spending {fee_paid} on a promotion that did not pay.",
    ),
    Question(
        "kpi.promo_roi",
        "Promotions losing sales to poor execution",
        "SELECT agreement_id, retailer_id, mechanic, compliance_pct, missed_revenue "
        "FROM kpi.promo_roi WHERE missed_revenue > 0 ORDER BY missed_revenue DESC, 1",
        "Fix the store execution of promotion {agreement_id} with retailer {retailer_id}.",
        "Compliance is {compliance_pct} and the missed revenue is {missed_revenue}.",
        "high",
        goal="fix_execution",
        impact="Running it as agreed could win back up to {missed_revenue} of sales for the same fee.",
    ),
    Question(
        "kpi.promo_pass_through",
        "Price cuts worth less to shoppers than the fee, even in the weeks they ran",
        "SELECT agreement_id, retailer_id, fee_paid, discount_amount, pass_through_pct, "
        "not_passed_on_amount, fee_per_promo_unit, discount_per_promo_unit_amount, "
        "fee_if_paid_per_unit FROM kpi.promo_pass_through WHERE suggestion = 'pay_per_unit' "
        "ORDER BY not_passed_on_amount DESC, 1",
        "Ask retailer {retailer_id} to replace the fixed fee of {agreement_id} with a payment "
        "per unit sold.",
        "Shoppers got {discount_amount} of discount for {fee_paid} of fees.",
        "high",
        goal="cut_spend",
        impact="Paid per unit sold, the fee would have been about {fee_if_paid_per_unit}.",
    ),
    Question(
        "kpi.promo_pass_through",
        "Price cuts that were fair while they ran, but ran in too few weeks",
        "SELECT agreement_id, retailer_id, fee_paid, live_weeks_pct, not_passed_on_amount "
        "FROM kpi.promo_pass_through WHERE suggestion = 'pay_for_live_weeks' "
        "ORDER BY not_passed_on_amount DESC, 1",
        "Agree with retailer {retailer_id} to pay {agreement_id} only for weeks the price is "
        "live.",
        "The promotional price was live in {live_weeks_pct} of the weeks.",
        goal="fix_execution",
        impact="About {not_passed_on_amount} of the fee bought weeks at full price.",
    ),
    Question(
        "kpi.promo_pass_through",
        "Money not passed on, by retailer",
        "SELECT retailer_id, count(*) AS agreements, sum(fee_paid) AS fee_paid, "
        "sum(not_passed_on_amount) AS not_passed_on_amount, 100.0 * (sum(fee_paid) - "
        "sum(not_passed_on_amount)) / nullif(sum(fee_paid), 0) AS reached_shoppers_pct "
        "FROM kpi.promo_pass_through WHERE suggestion <> 'not_enough_data' GROUP BY 1 "
        "HAVING sum(not_passed_on_amount) > 0 ORDER BY 4 DESC, 1",
        "Ask retailer {retailer_id} for weekly sales and price data in the next contract.",
        "It has the largest gap: {not_passed_on_amount} of {fee_paid} did not reach "
        "shoppers.",
        goal="strengthen_proof",
        impact="Seeing the price each week lets the brand pay only for what shoppers got.",
    ),
    Question(
        "kpi.promo_pass_through",
        "Price cuts where the retailer added to what the brand paid",
        "SELECT agreement_id, retailer_id, fee_paid, discount_amount, pass_through_pct "
        "FROM kpi.promo_pass_through WHERE suggestion = 'invest' "
        "ORDER BY discount_amount - fee_paid DESC, 1",
        "Offer retailer {retailer_id} the next price cut, on the terms of {agreement_id}.",
        "Shoppers got {discount_amount} of discount for {fee_paid} of fees.",
        goal="earn_more",
        impact="The same rupee of fee buys shoppers a bigger discount here.",
    ),
    Question(
        "kpi.deduction_anomalies",
        "Retailer months that look unusual",
        "SELECT retailer_id, month, kind, flagged, deductions, rate_pct, baseline_rate_pct, "
        "amount_at_stake FROM kpi.deduction_anomalies ORDER BY amount_at_stake DESC, 1, 2",
        "Raise the {month} deductions with retailer {retailer_id}.",
        "That month is unusual against its own history, with {amount_at_stake} at stake.",
        "high",
        goal="recover_money",
        impact="Up to {amount_at_stake} can be questioned with the retailer.",
    ),
    Question(
        "kpi.store_visit_plan",
        "Agreements with too few store visits",
        "SELECT agreement_id, retailer_id, stores_in_scope, visits_needed, held_cases, "
        "fee_exposed_per_month FROM kpi.store_visit_plan "
        "ORDER BY fee_exposed_per_month DESC, 1",
        "Plan {visits_needed} more store visits a month for agreement {agreement_id}.",
        "{fee_exposed_per_month} of monthly fee cannot be checked while visits are too few.",
        goal="strengthen_proof",
        impact="Enough visits make {fee_exposed_per_month} of fee a month possible to check.",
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
        goal="fix_execution",
        impact="Better execution earns more sales from the fee that is already paid.",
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
        goal="fix_execution",
        impact="A store that runs the promotion as agreed earns sales on the same fee.",
    ),
    Question(
        "kpi.promo_reorder",
        "Largest reorders for promotions proposed for extension",
        "SELECT agreement_id, product_id, reorder_units, value, urgent "
        "FROM kpi.promo_reorder ORDER BY urgent DESC, value DESC, 1, 2",
        "Plan the reorder of {product_id} for promotion {agreement_id}.",
        "The plan is {reorder_units} units worth {value}; check the stock on hand first.",
        goal="earn_more",
        impact="Stock on the shelf keeps {value} of planned sales possible.",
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
        goal="earn_more",
        impact="Repeating what worked raises the sales earned per rupee of fee.",
    ),
    Question(
        "clean.deductions",
        "Deducted amount by retailer",
        "SELECT retailer_id, count(*) AS deductions, sum(amount) AS amount "
        "FROM clean.deductions GROUP BY 1 ORDER BY 3 DESC, 1",
        "Start the next deduction review with retailer {retailer_id}.",
        "It deducted the most: {amount} over {deductions} deductions.",
        goal="recover_money",
        impact="The largest deductions are where an unearned one costs the most.",
    ),
    Question(
        "clean.visits",
        "Out-of-stock visits by month",
        "SELECT month, count(*) AS visits, "
        "avg(CASE WHEN out_of_stock THEN 100.0 ELSE 0 END) AS out_of_stock_pct "
        "FROM clean.visits GROUP BY 1 ORDER BY 3 DESC, 1",
        "Check supply for the promoted products against the {month} visits.",
        "It is the month with the highest out-of-stock rate: {out_of_stock_pct} of {visits} visits.",
        goal="fix_execution",
        impact="A promotion earns nothing while its product is off the shelf.",
    ),
    Question(
        "clean.stores",
        "Stores by retailer",
        "SELECT retailer_id, count(*) AS stores FROM clean.stores GROUP BY 1 ORDER BY 2 DESC, 1",
    ),
)

# Good practice that holds whatever the data says. Shown as general advice, never as a finding.
GENERAL: dict[str, tuple[tuple[str, str], ...]] = {
    "agreements": (
        (
            "Write every change to an agreement as a numbered amendment.",
            "A change agreed by phone or email cannot be shown when a deduction is questioned.",
        ),
    ),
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
    "kpi.promo_pass_through": (
        (
            "Agree in each contract what the fee buys and how both sides will see it.",
            "A shared view of price and sales makes a gap a fact to discuss, not an accusation.",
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
