"""The Playground: a question asked of the whole application, narrowed to a scope the person chose."""

from __future__ import annotations

import json
from typing import Any

import pytest
from sqlalchemy import select

from contract.model import FakeModel, ModelError
from service.models import AuditEntry
from tests.test_studio import new_use_case, ok
from tests.test_studio import world as studio_world  # noqa: F401 - the fixture itself


@pytest.fixture(scope="module")
def world(studio_world: dict[str, Any]) -> dict[str, Any]:  # noqa: F811
    """The Studio tests' app, users and data, shared with this module."""
    return studio_world


REPLY = {
    "answer": "Two **KPIs** are approved.",
    "points": ["Amount filed is INR 0.00"],
    "follow_ups": ["Which are waiting?"],
    "used": [1, 99],
    "enough_context": True,
}


def ask(
    world: dict[str, Any], scope: dict[str, Any] | None = None, **extra: Any
) -> Any:
    body = {"question": "Which KPIs are approved?", "scope": scope or {}, **extra}
    return world["analyst"].post("/api/playground/ask", json=body)


def seen(model: FakeModel) -> dict[str, Any]:
    payload: dict[str, Any] = json.loads(model.seen[-1][-1].content)
    return payload


def test_the_scopes_list_use_cases_areas_and_kpis(world: dict[str, Any]) -> None:
    ident = new_use_case(world, 601, subjects=["dispute-recovery"])["id"]
    ok(world["admin"].post(f"/api/studio/test-run?useCase={ident}"), 202)
    got = ok(world["account_manager"].get(f"/api/playground/scopes?useCase={ident}"))
    assert any(u["id"] == ident for u in got["useCases"])
    finance = next(a for a in got["areas"] if a["key"] == "commercial-finance")
    assert "dispute-recovery" in {s["key"] for s in finance["subjects"]}
    assert got["kpis"] and all(
        k["areaKey"] == "commercial-finance/dispute-recovery" for k in got["kpis"]
    )
    assert set(got) >= {"dataset", "model"}


def test_a_scoped_question_is_given_the_scope_and_its_kpis_in_full(
    world: dict[str, Any],
) -> None:
    ident = new_use_case(world, 602, subjects=["dispute-recovery"])["id"]
    ok(world["admin"].post(f"/api/studio/test-run?useCase={ident}"), 202)
    model = FakeModel([json.dumps(REPLY)])
    world["app"].state.make_model = lambda: model
    got = ok(
        ask(
            world,
            {
                "useCase": ident,
                "area": "commercial-finance",
                "subject": "dispute-recovery",
            },
        )
    )
    assert got["source"] == "model"
    assert got["answer"].startswith("Two **KPIs**")  # Markdown is passed on as written
    assert got["followUps"] == ["Which are waiting?"]
    # `used` 99 is no document: dropped; 1 is the scope, shown as a source
    assert got["sources"] == [{"title": "The scope you chose", "kind": "scope"}]
    docs = seen(model)["documents"]
    scope = docs[0]["text"]
    assert "Subject Area Dispute recovery" in scope and "KPIs in this scope" in scope
    assert "Deducted amount" in scope  # a KPI of the scope, with its value or state
    assert any(d["kind"] == "app" for d in docs)  # the application at a glance
    assert seen(model)["scope"].startswith("use case")


def test_chosen_kpis_narrow_the_scope_to_those_kpis(world: dict[str, Any]) -> None:
    ident = new_use_case(world, 603, subjects=["dispute-recovery"])["id"]
    ok(world["admin"].post(f"/api/studio/test-run?useCase={ident}"), 202)
    kpis = ok(world["admin"].get(f"/api/playground/scopes?useCase={ident}"))["kpis"]
    pick = [kpis[0]["id"]]
    model = FakeModel([json.dumps(REPLY)])
    world["app"].state.make_model = lambda: model
    ok(ask(world, {"useCase": ident, "kpis": pick}))
    scope = seen(model)["documents"][0]["text"]
    assert kpis[0]["name"] in scope
    assert kpis[1]["name"] not in scope  # not chosen: not in the scope


def test_a_deduction_id_in_the_question_brings_its_finding(
    world: dict[str, Any],
) -> None:
    ident = new_use_case(world, 604)["id"]
    ok(world["admin"].post(f"/api/studio/test-run?useCase={ident}"), 202)
    model = FakeModel([json.dumps({**REPLY, "used": [3]})])
    world["app"].state.make_model = lambda: model
    got = ok(
        ask(world, {"useCase": ident}, question="Why was D0001 decided like that?")
    )
    assert any(d["title"] == "Deduction D0001" for d in seen(model)["documents"])
    assert got["source"] == "model"


def test_what_the_model_is_given_holds_no_people_or_secrets(
    world: dict[str, Any],
) -> None:
    model = FakeModel([json.dumps(REPLY)])
    world["app"].state.make_model = lambda: model
    ok(ask(world))
    given = json.dumps(seen(model))
    assert "@test.local" not in given  # no user list
    assert "correct-horse" not in given and "password" not in given.lower()


def test_without_a_usable_model_it_lists_what_the_application_holds(
    world: dict[str, Any],
) -> None:
    world["app"].state.make_model = lambda: None
    got = ok(ask(world, question="Which KPIs and Subject Areas exist?"))
    assert got["source"] == "data" and got["reason"] == "no model is configured"
    assert got["answer"] and got["sources"] and got["model"] == ""

    def broken() -> Any:
        raise ModelError("no key")

    world["app"].state.make_model = broken
    again = ok(ask(world))
    assert again["source"] == "data"
    assert again["reason"] == "the model could not be reached"


def test_every_question_counts_towards_the_limit_and_only_the_cost_is_audited(
    world: dict[str, Any],
) -> None:
    model = FakeModel([json.dumps(REPLY)] * 3)
    world["app"].state.make_model = lambda: model
    ok(ask(world))
    with world["app"].state.sessions() as db:
        entry = db.scalars(
            select(AuditEntry)
            .where(AuditEntry.action == "playground.asked")
            .order_by(AuditEntry.id.desc())
        ).first()
    assert entry is not None and "Which KPIs" not in json.dumps(entry.detail)

    throttle = world["app"].state.playground
    throttle.attempts = 1
    throttle.clear(str(next(iter(throttle._failures), "")))
    try:
        for _ in range(2):
            got = ok(ask(world))
        assert got == {
            "source": "none",
            "reason": "too many questions in a few minutes",
        }
    finally:
        throttle.attempts = 30


def test_a_question_needs_text_and_a_sane_scope(world: dict[str, Any]) -> None:
    bad = world["analyst"].post(
        "/api/playground/ask", json={"question": "", "scope": {}}
    )
    assert bad.status_code == 422
    many = world["analyst"].post(
        "/api/playground/ask",
        json={"question": "x", "scope": {"kpis": [str(i) for i in range(40)]}},
    )
    assert many.status_code == 422
