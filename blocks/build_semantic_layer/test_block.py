from __future__ import annotations

import datetime as dt
import json
from typing import Any

from contract.block import make_context
from contract.model import FakeModel, Model
from contract.store import Store

from .block import (
    BuildSemanticLayer,
    BuildSemanticLayerInput,
    BuildSemanticLayerOutput,
)

AREA = {
    "business_area": "Commercial finance",
    "subject_area": "Store execution",
    "problem": "Prove which promotions ran in the stores.",
    "tables": ["clean.visits", "clean.nothing_here"],
}
ONTOLOGY = "entities:\n  store:\n    from: clean.stores\n    props: [region, cluster]\n"


def make_store() -> Store:
    store = Store()
    store.write(
        "clean.stores",
        [
            {
                "store_id": f"S{i}",
                "retailer_id": "R1",
                "region": "north" if i % 2 else "south",
            }
            for i in range(10)
        ],
    )
    store.write(
        "clean.visits",
        [
            {
                "visit_id": f"V{i}",
                "store_id": f"S{i % 10}",
                "month": "2026-01",
                "date": dt.date(2026, 1, 1 + i % 20),
                "display_present": i % 2 == 0,
                "amount": float(i),
            }
            for i in range(40)
        ],
    )
    store.write(
        "kpi.store_month_compliance",
        [{"store_id": "S1", "month": "2026-01", "visits": 4, "complies": True}],
    )
    return store


def run(model: Model | None, **settings: Any) -> BuildSemanticLayerOutput:
    ctx = make_context(
        store=make_store(),
        model=model,
        settings={"areas": [json.dumps(AREA)], "ontology": ONTOLOGY, **settings},
    )
    return BuildSemanticLayer().run(BuildSemanticLayerInput(), ctx).output


def draft(**extra: Any) -> str:
    base: dict[str, Any] = {
        "entities": [
            {
                "table": "clean.visits",
                "description": "A rep's check of one store in one month.",
                "columns": [
                    {
                        "column": "display_present",
                        "description": "The end-cap was set up.",
                    }
                ],
            }
        ],
        "measures": [
            {
                "name": "display_rate",
                "table": "clean.visits",
                "expression": "avg(CASE WHEN display_present THEN 1.0 ELSE 0.0 END)",
                "unit": "share",
                "description": "Visits with the display up.",
            }
        ],
        "areas": [
            {
                "business_area": "Commercial finance",
                "subject_area": "Store execution",
                "tables": ["clean.stores"],
                "gaps": ["no photos of the displays"],
            }
        ],
        "glossary": {"end-cap": "A display at the end of an aisle."},
    }
    return json.dumps({**base, **extra})


def test_the_rules_describe_the_real_tables() -> None:
    out = run(None)
    sem = out.semantic
    by = {e.name: e for e in sem.entities}
    assert set(by) == {"stores", "visits", "kpi_store_month_compliance"}
    assert by["stores"].primary_key == "store_id"
    roles = {c.name: c.role for c in by["visits"].columns}
    assert roles["store_id"] == "key" and roles["month"] == "time"
    assert roles["date"] == "time" and roles["display_present"] == "flag"
    assert roles["amount"] == "measure"
    assert any(
        r.from_entity == "visits" and r.to_entity == "stores" for r in sem.relationships
    )
    assert "A store (region, cluster)" in by["stores"].description  # from the ontology
    assert sem.source == "rules" and not out.used_model


def test_an_area_reports_what_exists_and_what_is_missing() -> None:
    cover = run(None).semantic.coverage[0]
    assert cover.entities == ["visits"]
    assert cover.missing_tables == ["clean.nothing_here"]


def test_a_valid_model_answer_adds_meanings_measures_and_gaps() -> None:
    model = FakeModel([draft()])
    out = run(model)
    sem = out.semantic
    visits = next(e for e in sem.entities if e.name == "visits")
    assert sem.source == "model" and out.used_model
    assert visits.description == "A rep's check of one store in one month."
    assert next(
        c for c in visits.columns if c.name == "display_present"
    ).description.startswith("The end-cap")
    assert any(m.name == "display_rate" and m.source == "model" for m in sem.measures)
    cover = sem.coverage[0]
    assert cover.gaps == ["no photos of the displays"] and "stores" in cover.entities
    assert sem.glossary["end-cap"]


def test_a_wrong_column_is_sent_back_and_the_second_answer_is_used() -> None:
    bad = draft(
        entities=[
            {
                "table": "clean.visits",
                "description": "x",
                "columns": [{"column": "colour", "description": "y"}],
            }
        ]
    )
    model = FakeModel([bad, draft()])
    out = run(model)
    assert out.used_model and len(model.calls) == 2
    assert "colour" in model.seen[1][-1].content


def test_a_measure_that_does_not_run_is_never_kept() -> None:
    broken = draft(
        measures=[
            {"name": "m", "table": "clean.visits", "expression": "sum(nonsense_col)"}
        ]
    )
    model = FakeModel([broken, broken])
    out = run(model)
    assert not out.used_model
    assert out.semantic.source == "rules" and out.semantic.problems
    assert all(m.source == "rules" for m in out.semantic.measures)


def test_a_model_that_fails_leaves_the_rules_version() -> None:
    out = run(FakeModel([]))
    assert out.semantic.source == "rules" and out.entities == 3


def test_use_model_off_never_calls_the_model() -> None:
    model = FakeModel([draft()])
    out = run(model, use_model=False)
    assert not out.used_model and model.calls == []


def test_an_unchanged_schema_reuses_the_saved_draft_and_never_calls_the_model() -> None:
    first = run(FakeModel([draft()]))
    assert first.draft and first.schema_hash and not first.reused
    model = FakeModel([])  # would raise if called
    again = run(model, previous=json.dumps(first.draft))
    assert again.reused and again.used_model and model.calls == []
    assert again.semantic.coverage[0].gaps == ["no photos of the displays"]


def test_a_changed_schema_does_not_reuse_the_saved_draft() -> None:
    first = run(FakeModel([draft()]))
    stale = {**first.draft, "hash": "something-else"}
    model = FakeModel([draft()])
    again = run(model, previous=json.dumps(stale))
    assert not again.reused and len(model.calls) == 1
