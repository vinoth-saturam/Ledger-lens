from __future__ import annotations

import datetime as dt
import json
from typing import Any

from contract.block import make_context
from contract.model import FakeModel, Model
from contract.store import Store

from .block import (
    ProposeKpis,
    ProposeKpisInput,
    ProposeKpisOutput,
    SemanticModel,
)

AREA = {
    "business_area": "Commercial finance",
    "subject_area": "Promotion deductions",
    "problem": "Find deductions that were not earned.",
    "tables": ["clean.deductions"],
}


def make_store() -> Store:
    store = Store()
    store.write(
        "clean.deductions",
        [
            {
                "deduction_id": f"D{i}",
                "retailer_id": "R1" if i % 2 else "R2",
                "month": f"2026-0{1 + i % 3}",
                "amount": 1000.0 + i,
            }
            for i in range(12)
        ],
    )
    store.write(
        "clean.visits",
        [
            {"visit_id": f"V{i}", "month": "2026-01", "out_of_stock": i % 4 == 0}
            for i in range(8)
        ],
    )
    return store


def semantic() -> SemanticModel:
    def entity(
        table: str, columns: list[tuple[str, str, str]], rows: int
    ) -> dict[str, Any]:
        return {
            "name": table.split(".")[1],
            "table": table,
            "layer": "clean",
            "row_count": rows,
            "columns": [{"name": n, "type": t, "role": r} for n, t, r in columns],
        }

    return SemanticModel.model_validate(
        {
            "entities": [
                entity(
                    "clean.deductions",
                    [
                        ("deduction_id", "VARCHAR", "key"),
                        ("retailer_id", "VARCHAR", "key"),
                        ("month", "VARCHAR", "dimension"),
                        ("amount", "DOUBLE", "measure"),
                    ],
                    12,
                ),
                entity(
                    "clean.visits",
                    [
                        ("visit_id", "VARCHAR", "key"),
                        ("month", "VARCHAR", "dimension"),
                        ("out_of_stock", "BOOLEAN", "flag"),
                    ],
                    8,
                ),
            ],
            "measures": [
                {
                    "name": "deductions_sum_amount",
                    "entity": "deductions",
                    "expression": 'sum("amount")',
                },
                {
                    "name": "visits_out_of_stock_rate",
                    "entity": "visits",
                    "expression": 'avg(CASE WHEN "out_of_stock" THEN 1.0 ELSE 0.0 END)',
                },
            ],
            "coverage": [
                {
                    "business_area": "Commercial finance",
                    "subject_area": "Promotion deductions",
                    "entities": ["deductions"],
                }
            ],
        }
    )


def run(model: Model | None, **settings: Any) -> tuple[ProposeKpisOutput, Any]:
    ctx = make_context(
        store=make_store(),
        model=model,
        settings={"areas": [json.dumps(AREA)], **settings},
    )
    result = ProposeKpis().run(ProposeKpisInput(semantic=semantic()), ctx)
    return result.output, ctx


def test_rules_propose_checked_kpis_only_for_the_areas_tables() -> None:
    out, _ = run(None)
    names = {p.name for p in out.proposals}
    assert names == {"Deducted amount", "Deducted amount by month"}
    headline = next(p for p in out.proposals if p.name == "Deducted amount")
    assert headline.value == sum(1000.0 + i for i in range(12))
    assert headline.unit == "INR" and headline.sources == ["clean.deductions"]
    assert headline.business_area == "Commercial finance"
    assert headline.id.startswith("commercial_finance_promotion_deductions_")
    by_month = next(p for p in out.proposals if p.name.endswith("by month"))
    assert by_month.rows == 3 and by_month.sample[0]["label"] == "2026-01"


def test_an_approved_or_rejected_kpi_is_not_proposed_again() -> None:
    out, _ = run(None, existing=[json.dumps({"id": "x", "name": "Deducted amount"})])
    assert {p.name for p in out.proposals} == {"Deducted amount by month"}


def script(*steps: dict[str, Any]) -> list[str]:
    return [json.dumps(s) for s in steps]


def test_the_agent_keeps_some_candidates_and_adds_a_tried_kpi() -> None:
    new_sql = (
        "SELECT retailer_id AS label, sum(amount) AS value FROM clean.deductions "
        "GROUP BY 1 ORDER BY 1"
    )
    model = FakeModel(
        script(
            {"tool": "describe_tables", "args": {}},
            {"tool": "try_sql", "args": {"sql": new_sql}},
            {
                "tool": "final_answer",
                "args": {
                    "keep": ["deducted_amount"],
                    "new": [
                        {
                            "name": "Deducted by retailer",
                            "unit": "INR",
                            "grain": "retailer",
                            "definition": "Deductions per retailer.",
                            "sql": new_sql,
                            "rationale": "Shows which retailer deducts most.",
                        }
                    ],
                },
            },
        )
    )
    out, _ = run(model)
    assert out.agent_areas == 1
    by_name = {p.name: p for p in out.proposals}
    assert set(by_name) == {"Deducted amount", "Deducted by retailer"}
    assert by_name["Deducted by retailer"].origin == "agent"
    assert by_name["Deducted by retailer"].rows == 2


def test_an_agent_kpi_that_fails_the_guard_is_dropped_by_code() -> None:
    model = FakeModel(
        script(
            {
                "tool": "final_answer",
                "args": {
                    "keep": [],
                    "new": [
                        {
                            "name": "Raw peek",
                            "definition": "x",
                            "sql": "SELECT count(*) AS value FROM raw.deductions",
                        },
                        {
                            "name": "Wipe",
                            "definition": "x",
                            "sql": "DROP TABLE clean.deductions",
                        },
                        {
                            "name": "No value",
                            "definition": "x",
                            "sql": "SELECT 1 AS other FROM clean.deductions",
                        },
                        {
                            "name": "Fine",
                            "definition": "x",
                            "sql": "SELECT count(*) AS value FROM clean.deductions",
                        },
                    ],
                },
            }
        )
    )
    out, ctx = run(model)
    assert [p.name for p in out.proposals] == ["Fine"]
    assert out.dropped == 3
    assert "clean.deductions" in {t for t in ctx.store.tables()}  # nothing was dropped


def test_a_model_that_fails_leaves_the_rules_candidates() -> None:
    out, _ = run(FakeModel([]))
    assert out.agent_areas == 1
    assert {p.name for p in out.proposals} == {
        "Deducted amount",
        "Deducted amount by month",
    }


def test_use_model_off_never_calls_the_model() -> None:
    model = FakeModel([])
    out, _ = run(model, use_model=False)
    assert out.agent_areas == 0 and model.calls == []


def test_the_cap_per_area_holds() -> None:
    out, _ = run(None, max_per_area=1)
    assert len(out.proposals) == 1


def test_date_columns_in_a_sample_are_plain_text() -> None:
    store = make_store()
    store.write(
        "clean.deductions",
        [
            {
                "deduction_id": "D1",
                "month": "2026-01",
                "amount": 5.0,
                "d": dt.date(2026, 1, 1),
            }
        ],
    )
    ctx = make_context(store=store, settings={"areas": [json.dumps(AREA)]})
    out = ProposeKpis().run(ProposeKpisInput(semantic=semantic()), ctx).output
    json.dumps([p.model_dump() for p in out.proposals])


def test_the_agent_is_not_asked_again_when_nothing_changed_unless_forced() -> None:
    sem = semantic()
    sem.schema_hash = "abc"

    def go(model: FakeModel, **settings: Any) -> ProposeKpisOutput:
        ctx = make_context(
            store=make_store(),
            model=model,
            settings={"areas": [json.dumps(AREA)], "skip_agent_for": "abc", **settings},
        )
        return ProposeKpis().run(ProposeKpisInput(semantic=sem), ctx).output

    quiet = FakeModel([])
    assert go(quiet).agent_areas == 0 and quiet.calls == []
    asked = FakeModel(
        script(
            {"tool": "final_answer", "args": {"keep": ["deducted_amount"], "new": []}}
        )
    )
    assert go(asked, force_agent=True).agent_areas == 1


def test_names_lose_table_words() -> None:
    from .block import plain

    assert (
        plain("Average units in kpi promo sales lift")
        == "Average units in promo sales lift"
    )
    assert (
        plain("average shelf share pct in visits")
        == "Average shelf share percent in visits"
    )
    assert (
        plain("Number of rows in kpi  dispute_ledger")
        == "Number of rows in dispute ledger"
    )
