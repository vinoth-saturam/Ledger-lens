from __future__ import annotations

import json
from typing import Any

from contract.block import make_context
from contract.store import Store

from .block import (
    ComputeApprovedKpis,
    ComputeApprovedKpisInput,
    ComputeApprovedKpisOutput,
)


def kpi(id_: str, sql: str, **extra: Any) -> str:
    return json.dumps(
        {
            "id": id_,
            "name": id_.replace("_", " "),
            "business_area": "Commercial finance",
            "subject_area": "Promotion deductions",
            "unit": "INR",
            "sql": sql,
            **extra,
        }
    )


def run(
    approved: list[str], proposals: list[dict[str, Any]] | None = None
) -> tuple[ComputeApprovedKpisOutput, Store]:
    store = Store()
    store.write(
        "clean.deductions",
        [
            {
                "deduction_id": f"D{i}",
                "month": f"2026-0{1 + i % 2}",
                "amount": 10.0 * (i + 1),
            }
            for i in range(4)
        ],
    )
    ctx = make_context(store=store, settings={"approved": approved})
    inputs = ComputeApprovedKpisInput.model_validate({"proposals": proposals or []})
    return ComputeApprovedKpis().run(inputs, ctx).output, store


def test_nothing_approved_computes_nothing_and_writes_nothing() -> None:
    out, store = run([])
    assert out.computed == [] and out.failed == []
    assert "kpi.approved_kpis" not in store.tables()


def test_an_approved_kpi_becomes_a_table_and_a_summary_row() -> None:
    out, store = run(
        [
            kpi("deducted", "SELECT sum(amount) AS value FROM clean.deductions"),
            kpi(
                "by_month",
                "SELECT month AS label, sum(amount) AS value FROM clean.deductions GROUP BY 1 ORDER BY 1",
            ),
        ]
    )
    assert [c.id for c in out.computed] == ["deducted", "by_month"]
    first = out.computed[0]
    assert first.value == 100.0 and first.table.startswith("kpi.kpi_deducted_")
    assert out.computed[1].rows == 2
    assert store.query(f"SELECT value FROM {first.table}") == [{"value": 100.0}]
    summary = store.query("SELECT kpi_id, value FROM kpi.approved_kpis ORDER BY kpi_id")
    assert summary == [
        {"kpi_id": "by_month", "value": 60.0},
        {"kpi_id": "deducted", "value": 100.0},
    ]


def test_a_kpi_that_no_longer_runs_is_reported_and_the_rest_still_compute() -> None:
    out, store = run(
        [
            kpi("gone", "SELECT sum(amount) AS value FROM clean.removed_table"),
            kpi("wipe", "DROP TABLE clean.deductions"),
            kpi("raw", "SELECT count(*) AS value FROM raw.deductions"),
            kpi("fine", "SELECT count(*) AS value FROM clean.deductions"),
            "not json",
        ]
    )
    assert [c.id for c in out.computed] == ["fine"]
    assert len(out.failed) == 4
    assert "clean.deductions" in store.tables()


def test_waiting_counts_the_proposals_nobody_approved() -> None:
    def proposal(i: str) -> dict[str, Any]:
        return {
            "id": i,
            "name": i,
            "business_area": "a",
            "subject_area": "b",
            "sql": "SELECT 1 AS value FROM clean.deductions",
        }

    out, _ = run(
        [kpi("p1", "SELECT count(*) AS value FROM clean.deductions")],
        [proposal("p1"), proposal("p2"), proposal("p3")],
    )
    assert out.waiting == 2


def test_a_kpi_about_key_accounts_still_gets_a_table() -> None:
    out, store = run(
        [kpi("key_account_share", "SELECT count(*) AS value FROM clean.deductions")]
    )
    assert [c.id for c in out.computed] == ["key_account_share"]
    assert "_key" not in out.computed[0].table
    assert store.query(f"SELECT value FROM {out.computed[0].table}") == [{"value": 4}]
