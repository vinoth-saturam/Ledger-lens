from __future__ import annotations

import json
from typing import Any

from contract.block import BlockContext, BlockResult, make_context
from contract.model import FakeModel
from contract.store import Store

from .block import (
    RankRevenueOpportunities,
    RankRevenueOpportunitiesInput,
    RankRevenueOpportunitiesOutput,
    headline_is_grounded,
    inr,
)


def score(
    did: str,
    retailer: str = "R01",
    route: str = "analyst",
    expected: float = 70000.0,
    **kw: Any,
) -> dict[str, Any]:
    return {
        "deduction_id": did,
        "retailer_id": retailer,
        "reason": "wrong_stores",
        "route": route,
        "exception": "OVER_LIMIT" if route == "analyst" else None,
        "amount": 100000.0,
        "win_rate": 0.7,
        "expected_amount": expected,
        "basis": "prior",
        "why": "No settled disputes to learn from yet: 70% is the starting rate.",
    } | kw


def estimate(
    aid: str,
    recommendation: str,
    fee: float = 100000.0,
    margin: float = 400000.0,
    months: int = 4,
    missed: float = 0.0,
) -> dict[str, Any]:
    return {
        "agreement_id": aid,
        "retailer_id": "R02",
        "months": months,
        "fee_paid": fee,
        "incremental_revenue": margin,
        "incremental_margin": margin,
        "missed_revenue": missed,
        "recommendation": recommendation,
        "confidence": "high",
        "why": f"{aid} did something.",
        "evidence": [{"source": "agreements", "id": aid}],
    }


def plan(aid: str = "A004", fee: float = 90000.0) -> dict[str, Any]:
    return {
        "agreement_id": aid,
        "retailer_id": "R03",
        "visits_needed": 2,
        "fee_exposed_per_month": fee,
        "stores": [
            {
                "store_id": "S002",
                "cluster": "C3",
                "region": "North",
                "visits_in_window": 0,
            }
        ],
        "why": "Only 1 of 6 stores visited.",
        "evidence": [
            {"source": "agreements", "id": aid},
            {"source": "stores", "id": "S002"},
        ],
    }


def anomaly(retailer: str = "R05", amount: float = 120000.0) -> dict[str, Any]:
    return {
        "retailer_id": retailer,
        "month": "2026-05",
        "amount_at_stake": amount,
        "confidence": "medium",
        "why": "6 of 10 deductions were invalid.",
        "evidence": [{"source": "deductions", "id": "D9"}],
    }


def run(
    model: FakeModel | None = None,
    settings: dict[str, Any] | None = None,
    **parts: list[dict[str, Any]],
) -> tuple[BlockResult[RankRevenueOpportunitiesOutput], BlockContext]:
    store = Store()
    store.write(
        "clean.retailers",
        [
            {"retailer_id": "R01", "name": "Amberwell"},
            {"retailer_id": "R02", "name": "Emberleaf"},
        ],
    )
    ctx = make_context(store=store, settings=settings, model=model)
    return RankRevenueOpportunities().run(
        RankRevenueOpportunitiesInput.model_validate(parts), ctx
    ), ctx


def everything() -> dict[str, list[dict[str, Any]]]:
    return {
        "scores": [
            score("D1"),
            score("D2", expected=35000.0),
            score("D3", "R02", route="auto_filed"),
        ],
        "estimates": [
            estimate("A009", "extend"),
            estimate("A017", "renegotiate", fee=300000.0, margin=60000.0),
            estimate("A021", "fix_execution", missed=800000.0),
            estimate("A030", "keep"),
        ],
        "plans": [plan()],
        "anomalies": [anomaly()],
    }


def test_cash_to_claim_comes_before_upside_and_each_kind_is_ranked_by_worth() -> None:
    result, _ = run(None, None, **everything())
    rows = result.output.opportunities
    order = {"recover": 0, "save": 1, "risk": 2, "gain": 3}
    assert [r.kind for r in rows] == sorted(
        (r.kind for r in rows), key=order.__getitem__
    )
    for kind in order:
        worth = [r.worth for r in rows if r.kind == kind]
        assert worth == sorted(worth, reverse=True)
    # A promotion's 75,000 a month upside is smaller than the 105,000 of held disputes, but even a
    # much larger revenue estimate never goes above recoverable cash
    big, _ = run(
        None,
        None,
        scores=[score("D1", expected=1000.0)],
        estimates=[estimate("A9", "extend", margin=9000000.0)],
    )
    assert [r.kind for r in big.output.opportunities] == ["recover", "gain"]


def test_only_the_biggest_few_of_each_promotion_action_are_listed() -> None:
    many = [
        estimate(f"A{i:03d}", "extend", margin=100000.0 + i * 1000) for i in range(20)
    ]
    result, _ = run(None, {"max_per_source": 3}, estimates=many)
    keys = [r.key for r in result.output.opportunities]
    assert keys == ["roi:A019", "roi:A018", "roi:A017"]


def test_rows_have_amounts_worked_out_here() -> None:
    result, _ = run(None, None, **everything())
    rows = result.output.opportunities
    by = {r.key: r for r in rows}
    # held disputes of R01: 70,000 + 35,000 expected; the auto-filed R02 one is not a held case
    assert by["queue:R01"].worth == 105000.0 and by["queue:R01"].kind == "recover"
    assert "queue:R02" not in by
    # extend: (400,000 - 100,000) / 4 months
    assert by["roi:A009"].worth == 75000.0 and by["roi:A009"].kind == "gain"
    # renegotiate: (300,000 - 60,000) / 4 months a month lost
    assert by["roi:A017"].worth == 60000.0 and by["roi:A017"].kind == "save"
    assert by["roi:A021"].worth == 200000.0  # 800,000 missed over 4 months
    assert by["visits:A004"].worth == 90000.0 and by["visits:A004"].kind == "risk"
    assert by["anomaly:R05|2026-05"].worth == 120000.0
    assert "roi:A030" not in by  # keep is not an opportunity


def test_a_promotion_that_paid_back_nothing_extra_is_not_a_row() -> None:
    result, _ = run(
        None,
        None,
        estimates=[estimate("A001", "extend", fee=400000.0, margin=400000.0)],
    )
    assert result.output.opportunities == []


def test_names_come_from_the_retailers_table_and_fall_back_to_the_id() -> None:
    rows = {r.key: r for r in run(None, None, **everything())[0].output.opportunities}
    assert "Amberwell" in rows["queue:R01"].action
    assert "Emberleaf" in rows["roi:A009"].action
    assert "R05" in rows["anomaly:R05|2026-05"].action


def test_totals_are_kept_apart_by_kind() -> None:
    totals = run(None, None, **everything())[0].output.totals
    assert totals == {
        "recover": 105000.0,
        "gain": 75000.0,
        "save": 260000.0,
        "risk": 210000.0,
    }


def test_every_row_cites_evidence_and_the_queue_row_quotes_each_case() -> None:
    rows = {r.key: r for r in run(None, None, **everything())[0].output.opportunities}
    assert all(r.evidence for r in rows.values())
    assert [e.id for e in rows["queue:R01"].evidence] == ["D1", "D2"]
    assert "70% to win" in (rows["queue:R01"].evidence[0].quote or "")
    stores = [e for e in rows["visits:A004"].evidence if e.source == "stores"]
    assert stores and "C3" in (stores[0].quote or "")


def test_without_a_model_the_headline_is_the_template() -> None:
    result, _ = run(None, None, **everything())
    out = result.output
    assert out.headline_by == "template"
    assert (
        "5 opportunities" not in out.headline
        and f"{len(out.opportunities)} opportunities" in out.headline
    )
    assert "not added together" in out.headline


def headline_model(text: str) -> FakeModel:
    return FakeModel([json.dumps({"text": text})])


def test_a_grounded_model_headline_is_used() -> None:
    rows = run(None, None, **everything())[0].output.opportunities
    top = rows[0]
    text = (
        f"Start with this: {top.action} is worth {inr(top.worth)}. "
        f"There are {len(rows)} opportunities."
    )
    model = headline_model(text)
    result, ctx = run(model, None, **everything())
    assert result.output.headline_by == "model" and result.output.headline == text
    sent = json.loads(model.seen[0][-1].content)
    assert sent["top"][0]["worth_text"] == inr(
        top.worth
    )  # the model gets amounts already formatted


def test_a_headline_with_a_number_it_was_not_given_is_rejected() -> None:
    result, _ = run(
        headline_model("The team will recover ₹9,99,999 for sure."),
        None,
        **everything(),
    )
    assert result.output.headline_by == "template"
    assert "9,99,999" not in result.output.headline


def test_a_model_error_falls_back_to_the_template_and_the_run_goes_on() -> None:
    result, _ = run(
        FakeModel([]), None, **everything()
    )  # runs out of scripted replies: a ModelError
    assert result.output.headline_by == "template" and result.output.opportunities


def test_the_model_can_be_turned_off_and_is_not_asked_when_there_is_nothing() -> None:
    model = headline_model("unused")
    off, _ = run(model, {"write_headline": False}, **everything())
    empty, _ = run(model)
    assert (
        off.output.headline_by == "template" and empty.output.headline_by == "template"
    )
    assert model.seen == []
    assert "No opportunities" in empty.output.headline


def test_the_grounding_check_by_hand() -> None:
    given = '{"worth_text": "₹1,05,000", "counts": {"opportunities": 5}}'
    assert headline_is_grounded("₹1,05,000 is expected from 5 cases.", given, 700)
    assert not headline_is_grounded("₹1,05,001 is expected.", given, 700)
    assert not headline_is_grounded("about 1.05 lakh", given, 700)
    assert not headline_is_grounded("", given, 700)
    assert not headline_is_grounded("x" * 701, given, 700)
    assert (
        inr(123456) == "₹1,23,456"
        and inr(999) == "₹999"
        and inr(12345678) == "₹1,23,45,678"
    )


def test_totals_and_themes_cover_every_candidate_not_only_the_rows_shown() -> None:
    many = [
        estimate(f"A{i:03d}", "extend", margin=500000.0) for i in range(10)
    ]  # 100,000 a month each
    result, _ = run(None, {"max_per_source": 3}, estimates=many)
    out = result.output
    assert len(out.opportunities) == 3  # the biggest three are listed
    assert out.totals["gain"] == 1000000.0  # all ten are counted
    [theme] = out.themes
    assert (theme.count, theme.worth, theme.kind) == (10, 1000000.0, "gain")


def test_the_themes_come_in_the_order_a_director_reads_them() -> None:
    names = [t.theme for t in run(None, None, **everything())[0].output.themes]
    assert names == [
        "Open disputes held for the analyst",
        "Promotions that are not being run in the stores",
        "Promotions that cost more than they earned",
        "Agreements with too few store visits",
        "Retailers whose deductions turned unusual",
        "Promotions that paid back well",
    ]


def test_the_portfolio_is_worked_out_by_hand() -> None:
    estimates = [
        estimate(
            "A1", "extend", fee=100000.0, margin=400000.0
        ),  # measured: paid back 300,000
        estimate("A2", "renegotiate", fee=300000.0, margin=60000.0, missed=50000.0),
        estimate("A3", "keep", fee=100000.0, margin=100000.0),
        estimate(
            "A4", "not_enough_data", fee=999999.0, margin=0.0
        ),  # not measured: left out
    ]
    scores = [
        score("D1", expected=70000.0),
        score("D2", route="auto_filed", expected=35000.0),
    ]
    result, _ = run(
        None, None, estimates=estimates, scores=scores, plans=[plan(fee=90000.0)]
    )
    p = result.output.portfolio
    # fees 100,000 + 300,000 + 100,000 = 500,000; extra margin 400,000 + 60,000 + 100,000 = 560,000
    assert p["promotions_measured"] == 3
    assert p["promo_fees_paid"] == 500000.0 and p["promo_extra_margin"] == 560000.0
    assert p["promo_return_pct"] == 12.0  # (560,000 - 500,000) / 500,000
    assert p["fees_below_breakeven"] == 300000.0  # only the renegotiate one
    assert p["missed_revenue"] == 50000.0
    assert (p["open_disputes"], p["held_cases"]) == (2.0, 1.0)
    assert (p["expected_all"], p["expected_held"]) == (105000.0, 70000.0)
    assert p["open_amount"] == 200000.0 and p["visit_fee_exposed"] == 90000.0


def test_with_nothing_found_the_portfolio_is_zero_and_the_return_is_not_a_division() -> (
    None
):
    result, _ = run(None, None)
    assert result.output.portfolio["promo_return_pct"] == 0.0
    assert result.output.themes == [] and result.output.opportunities == []
