"""The Studio's routes, driven the way the screens drive them. No model, no Postgres."""

from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("fastapi", reason="install the app extra: make setup")

from fastapi.testclient import TestClient  # noqa: E402

from contract.model import FakeModel, ModelError  # noqa: E402
from service import studio, studio_api  # noqa: E402
from service.config import ROOT, Config, from_env  # noqa: E402
from service.main import create_app  # noqa: E402
from service.manage import create_user, migrate  # noqa: E402

HEADERS = {"X-Requested-With": "shelfguard"}


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, Any]]:
    base = tmp_path_factory.mktemp("studio")
    data = base / "data"
    subprocess.run(
        [sys.executable, "data/generate.py", "--seed", "42", "--out", str(data / "out")],
        cwd=ROOT, check=True, capture_output=True,
    )  # fmt: skip
    url = f"sqlite:///{base / 'app.db'}"
    migrate(url)
    for role in ("admin", "analyst", "account_manager"):
        create_user(url, f"{role}@test.local", role, role, "correct-horse-battery")
    config = Config(
        database_url=url,
        data_root=data,
        outbox_root=base / "outbox",
        runs_root=base / "runs",
        allowed_hosts=("testserver",),
        sign_in="email",
        background_runs=False,
        frontend_dist=None,
    )
    previous = os.environ.pop("MODEL_PROVIDER", None)
    with TestClient(create_app(config)) as app_client:
        clients = {}
        for role in ("admin", "analyst", "account_manager"):
            client = TestClient(app_client.app, headers=HEADERS)
            reply = client.post("/api/auth/login", json={"email": f"{role}@test.local"})
            assert reply.status_code == 200, reply.text
            clients[role] = client
        yield {"base": base, "app": app_client.app, **clients}
    if previous is not None:
        os.environ["MODEL_PROVIDER"] = previous


def ok(reply: Any, status: int = 200) -> Any:
    assert reply.status_code == status, reply.text
    return reply.json()


def activity(client: TestClient) -> dict[str, Any]:
    data: dict[str, Any] = ok(client.get("/api/studio/activity"))
    return data


def save(client: TestClient, **changes: Any) -> dict[str, Any]:
    """What the browser does: take the stored use case, change it, send it back."""
    now = activity(client)
    reply: dict[str, Any] = ok(
        client.put(
            "/api/studio/spec",
            json={"spec": {**now["spec"], **changes}, "version": now["version"]},
        )
    )
    return reply


def test_email_sign_in_still_needs_an_account(world: dict[str, Any]) -> None:
    stranger = TestClient(world["app"], headers=HEADERS)
    assert ok(stranger.get("/api/auth/mode")) == {"mode": "email"}
    reply = stranger.post("/api/auth/login", json={"email": "who@test.local"})
    assert reply.status_code == 401
    assert stranger.get("/api/studio/workspace").status_code == 401


def test_email_sign_in_is_refused_for_other_hosts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("APP_DATABASE_URL", "sqlite://")
    monkeypatch.setenv("APP_SIGN_IN", "email")
    monkeypatch.setenv("APP_ALLOWED_HOSTS", "shelfguard.example.com")
    with pytest.raises(RuntimeError, match="this machine only"):
        from_env()


def test_the_canvas_is_the_real_pipeline(world: dict[str, Any]) -> None:
    catalog = ok(world["admin"].get("/api/studio/workspace"))["catalog"]
    types = {n["type"] for n in catalog["graph"]["nodes"]}
    assert {f"sg-{s}" for s in ("load", "match", "route", "file")} <= types
    assert catalog["queueType"] in types
    keys = {f["key"] for b in catalog["blockTypes"].values() for f in b["fields"]}
    assert not keys & {"permissions", "guardrails", "hold_unclear", "limit_param"}
    assert "INR 200,000" in catalog["intake"]["changeLimit"]


def test_life_of_a_use_case(world: dict[str, Any]) -> None:
    admin, analyst = world["admin"], world["analyst"]
    catalog = ok(admin.get("/api/studio/workspace"))["catalog"]
    spec = {
        "kind": "process-automation", "area": "commercial-finance", "values": {},
        "touched": [], "subjects": ["promotion-deductions"], "subjectsPicked": True,
        "title": "ShelfGuard", "owner": "", "graph": catalog["graph"],
        "createdAt": 1,
    }  # fmt: skip
    ok(admin.put("/api/studio/spec", json={"spec": spec, "version": 0}))
    stale = admin.put("/api/studio/spec", json={"spec": spec, "version": 0})
    assert stale.status_code == 409

    ok(analyst.post("/api/studio/test-run"), 202)
    run = activity(admin)["testRuns"][0]
    assert run["state"] == "ok", run["errors"]
    assert run["steps"]["route"]["status"] == "ok"

    # No owner: refused, and the history says why. The server decides the stage.
    refused = save(admin, stage="live")["spec"]
    assert refused.get("stage", "draft") == "draft"
    assert "no owner" in refused["history"][-1]["text"]
    assert save(analyst, stage="live", owner="Finance")["spec"]["owner"] == "Finance"
    assert activity(admin)["spec"].get("stage", "draft") == "draft"

    assert save(admin, stage="sandbox")["spec"]["stage"] == "sandbox"
    assert activity(admin)["sandboxRuns"][0]["note"].startswith("out: Would file")
    assert not list((world["base"] / "outbox").rglob("*.md"))

    assert save(admin, stage="live")["spec"]["stage"] == "live"
    now = activity(admin)
    packs = list((world["base"] / "outbox").rglob("*.md"))
    assert packs and f"{len(packs)} new disputes" in now["liveRuns"][0]["note"]

    # The report is the run's, and the queue is what a person can act on.
    report = now["report"]
    assert report["source"]["mode"] == "live"
    assert report["periods"]["month"]["series"][0][-1] > 0
    decision = next(d for d in report["decisions"] if d["primary"] == "Approve")
    assert "held: over the filing limit" in decision["detail"]
    ok(
        analyst.post(
            f"/api/cases/{decision['id']}/actions",
            json={"action": decision["actions"][0], "version": decision["version"],
                  "note": "Approved in the report"},
        )
    )  # fmt: skip
    left = activity(admin)["report"]["decisions"]
    assert decision["id"] not in {d["id"] for d in left}

    assert save(admin, paused=True)["spec"]["paused"] is True
    assert not studio_api.run_due(world["app"])
    assert save(admin, stage="draft")["spec"]["stage"] == "draft"


def test_settings_on_the_canvas_are_checked(world: dict[str, Any]) -> None:
    admin = world["admin"]
    spec = activity(admin)["spec"]
    graph = spec["graph"]
    agent = next(n for n in graph["nodes"] if n["type"] == "sg-agent")
    agent["config"] = {"max_agent_cases": -1}
    assert "cannot be negative" in save(admin, graph=graph)["problems"][0]
    agent["config"] = {"max_agent_cases": 5}
    assert save(admin, graph=graph)["problems"] == []
    agent["off"] = True
    save(admin, graph=graph)
    refused = admin.post("/api/studio/test-run")
    assert refused.status_code == 409 and "off or missing" in refused.json()["detail"]


def test_account_manager_only_reads(world: dict[str, Any]) -> None:
    manager = world["account_manager"]
    assert manager.get("/api/studio/workspace").status_code == 200
    assert manager.post("/api/studio/test-run").status_code == 403
    reply = manager.put("/api/studio/spec", json={"spec": None, "version": 0})
    assert reply.status_code == 403


KINDS = [
    {"id": "process-automation", "title": "Process Automation", "description": "Acts",
     "fields": [
         {"key": "goal", "label": "Goal", "type": "textarea"},
         {"key": "action", "label": "The action", "type": "text"},
         {"key": "changeLimit", "label": "Change limit", "type": "text"},
     ]},
    {"id": "analytics", "title": "Analytics", "description": "Reports",
     "fields": [
         {"key": "goal", "label": "Goal", "type": "textarea"},
         {"key": "channel", "label": "Channel", "type": "select", "options": ["Email"]},
     ]},
]  # fmt: skip


def draft(world: dict[str, Any], who: str = "admin", kind: str | None = None) -> Any:
    return world[who].post(
        "/api/studio/draft",
        json={"text": "dispute unearned deductions", "kind": kind, "kinds": KINDS},
    )


def test_the_model_drafts_the_selected_use_case(world: dict[str, Any]) -> None:
    reply = {
        "kind": "analytics",
        "related": True,
        "summary": "Check the goal.",
        "values": {
            "goal": "Dispute deductions that were not earned.",
            "action": "Files a dispute",
            "changeLimit": "No limit at all",
            "channel": "Carrier pigeon",
        },
    }
    model = FakeModel([json.dumps(reply)])
    world["app"].state.make_model = lambda: model
    # The person picked Process Automation: the model's other kind is not taken, and
    # the pipeline's limit is never the model's to write.
    got = ok(draft(world, kind="process-automation"))
    assert got["source"] == "model" and got["kind"] == "process-automation"
    assert set(got["values"]) == {"goal", "action"}
    assert "changeLimit" not in model.seen[0][-1].content


def test_a_draft_without_a_usable_model_says_why(world: dict[str, Any]) -> None:
    world["app"].state.make_model = lambda: None
    assert ok(draft(world)) == {"source": "rules", "reason": "no model is configured"}

    def broken() -> Any:
        raise ModelError("no key")

    world["app"].state.make_model = broken
    assert ok(draft(world))["source"] == "rules"
    assert draft(world, who="account_manager").status_code == 403


@pytest.mark.parametrize(
    ("schedule", "expected"),
    [
        ("Every Monday, 07:00", dt.datetime(2026, 12, 7, 7)),
        ("Every weekday, 07:00", dt.datetime(2026, 12, 8, 7)),
        ("First of the month, 07:00", dt.datetime(2026, 12, 1, 7)),
        ("On demand", None),
    ],
)
def test_due_slot(schedule: str, expected: dt.datetime | None) -> None:
    assert studio.due_slot(schedule, dt.datetime(2026, 12, 8, 9)) == expected


def test_rupees_use_indian_grouping() -> None:
    assert studio.inr(100) == "₹100"
    assert studio.inr(12345678.4) == "₹1,23,45,678"


def test_scheme(tmp_path: Path) -> None:
    """The migrations apply to an empty database."""
    migrate(f"sqlite:///{tmp_path / 'new.db'}")
