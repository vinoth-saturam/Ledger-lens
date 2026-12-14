"""The web app service, end to end on generated data. No model key, no Postgres.

SQLite stands in for the app database; the migration is applied the same way as in
production.
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("fastapi", reason="install the app extra: make setup")

from fastapi.testclient import TestClient  # noqa: E402

from service.config import ROOT, Config  # noqa: E402
from service.main import create_app  # noqa: E402
from service.manage import create_user, migrate  # noqa: E402
from service.models import Run  # noqa: E402

PASSWORD = "correct-horse-battery"
HEADERS = {"X-Requested-With": "shelfguard"}
LIMIT = 200000


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, Any]]:
    base = tmp_path_factory.mktemp("app")
    data = base / "data"
    for name, seed in (("out", 42), ("second", 7)):
        subprocess.run(
            [sys.executable, "data/generate.py", "--seed", str(seed), "--out",
             str(data / name)],
            cwd=ROOT, check=True, capture_output=True,
        )  # fmt: skip
    url = f"sqlite:///{base / 'app.db'}"
    migrate(url)
    for role in ("admin", "analyst", "account_manager"):
        create_user(url, f"{role}@test.local", role, role, PASSWORD)
    config = Config(
        database_url=url,
        data_root=data,
        outbox_root=base / "outbox",
        runs_root=base / "runs",
        allowed_hosts=("testserver",),
        background_runs=False,
        frontend_dist=None,
    )
    previous = os.environ.pop("MODEL_PROVIDER", None)
    with TestClient(create_app(config)) as app_client:
        clients = {}
        for role in ("admin", "analyst", "account_manager"):
            client = TestClient(app_client.app, headers=HEADERS)
            reply = client.post(
                "/api/auth/login",
                json={"email": f"{role}@test.local", "password": PASSWORD},
            )
            assert reply.status_code == 200, reply.text
            clients[role] = client
        yield {"base": base, "config": config, "app": app_client.app, **clients}
    if previous is not None:
        os.environ["MODEL_PROVIDER"] = previous


def ok(reply: Any, status: int = 200) -> Any:
    assert reply.status_code == status, reply.text
    return reply.json()


def dataset_ids(client: TestClient) -> dict[str, int]:
    return {d["name"]: d["id"] for d in ok(client.get("/api/datasets"))}


def start(client: TestClient, dataset_id: int, mode: str) -> dict[str, Any]:
    run: dict[str, Any] = ok(
        client.post("/api/runs", json={"dataset_id": dataset_id, "mode": mode}), 202
    )
    assert run["status"] == "ok", run["errors"]
    return run


def count(run: dict[str, Any], route: str) -> int:
    return next(
        (g["count"] for g in run["summary"]["by_route"] if g["key"] == route), 0
    )


def test_sign_in_is_required_and_cross_site_writes_are_refused(
    world: dict[str, Any],
) -> None:
    stranger = TestClient(world["app"], headers=HEADERS)
    assert stranger.get("/api/flow").status_code == 401
    wrong = stranger.post(
        "/api/auth/login", json={"email": "admin@test.local", "password": "no"}
    )
    assert wrong.status_code == 401
    admin = world["admin"]
    forged = admin.post(
        "/api/usecase/live",
        json={"enabled": True},
        headers={"Origin": "http://evil.example"},
    )
    assert forged.status_code == 403
    bare = TestClient(world["app"])
    assert bare.post("/api/auth/logout").status_code == 403


def test_repeated_wrong_passwords_are_throttled(world: dict[str, Any]) -> None:
    client = TestClient(world["app"], headers=HEADERS)
    body = {"email": "nobody@test.local", "password": "wrong"}
    codes = [client.post("/api/auth/login", json=body).status_code for _ in range(7)]
    assert codes[:5] == [401] * 5 and codes[-1] == 429


def test_the_flow_is_read_from_the_use_case(world: dict[str, Any]) -> None:
    flow = ok(world["analyst"].get("/api/flow"))
    assert len(flow["steps"]) == 26
    assert [s["id"] for s in flow["stages"]] == [
        "load", "read", "match", "check", "file", "track",
    ]  # fmt: skip
    kinds = {s["id"]: s["kind"] for s in flow["steps"]}
    assert kinds["agent"] == "agent" and kinds["extract"] == "ai"
    assert not any("approv" in s["title"].lower() for s in flow["steps"])


def test_fixed_rules_cannot_be_changed(world: dict[str, Any]) -> None:
    admin, analyst = world["admin"], world["analyst"]
    path = "/api/flow/steps/route/settings"
    assert admin.put(path, json={"values": {"hold_unclear": False}}).status_code == 400
    assert (
        admin.put(path, json={"values": {"fallback_limit_inr": 1}}).status_code == 400
    )
    for step in (
        "rules",
        "final",
    ):  # the guard that keeps a model's wrong pick from a filing
        held = {"values": {"hold_ambiguous_model_matches": False}}
        path_held = f"/api/flow/steps/{step}/settings"
        assert admin.put(path_held, json=held).status_code == 400
    cap = "/api/flow/steps/cap/settings"
    assert analyst.put(cap, json={"values": {"cap": 5}}).status_code == 403
    assert admin.put(cap, json={"values": {"cap": "many"}}).status_code == 400
    assert admin.put(cap, json={"values": {"nope": 1}}).status_code == 400


def test_the_business_flow(world: dict[str, Any]) -> None:
    admin, analyst, kam = world["admin"], world["analyst"], world["account_manager"]
    ids = dataset_ids(admin)

    # Nothing is live until the checks pass.
    refused = analyst.post("/api/runs", json={"dataset_id": ids["out"], "mode": "live"})
    assert refused.status_code == 409
    assert admin.post("/api/usecase/live", json={"enabled": True}).status_code == 409

    # A test run reports and writes nothing.
    test = start(analyst, ids["out"], "test")
    assert test["summary"]["deductions"] == 600
    assert test["summary"]["valid_auto_filed"] == 0
    assert test["summary"]["auto_filed_without_citation"] == 0
    assert test["summary"]["packs_written"] == 0
    assert not (world["base"] / "outbox").exists()
    assert ok(analyst.get(f"/api/cases?dataset_id={ids['out']}"))["total"] == 0
    detail = ok(analyst.get(f"/api/runs/{test['id']}"))
    assert len(detail["steps"]) == 26

    start(analyst, ids["second"], "test")
    ok(admin.put("/api/usecase", json={"owner": "Finance", "setup_done": True}))
    assert ok(admin.get("/api/usecase"))["stage"] == "sandbox"
    assert (
        ok(admin.post("/api/usecase/live", json={"enabled": True}))["stage"] == "live"
    )

    # A live run files within the limit and queues the rest.
    live = start(analyst, ids["out"], "live")
    filed, held = count(live, "auto_filed"), count(live, "analyst")
    packs = list((world["base"] / "outbox" / "out").glob("dispute_D*.md"))
    assert len(packs) == filed > 0
    queue = ok(analyst.get(f"/api/cases?dataset_id={ids['out']}&limit=200"))
    assert queue["total"] == held > 0
    ledger = ok(analyst.get(f"/api/disputes?dataset_id={ids['out']}&limit=500"))
    assert ledger["total"] == filed
    assert all(d["amount"] <= LIMIT and d["filed_by"] == "Automatic"
               for d in ledger["items"])  # fmt: skip
    assert all(d["finding"] in ("invalid", "partial") for d in ledger["items"])
    pack = ok(analyst.get(f"/api/disputes/{ledger['items'][0]['id']}/pack"))
    assert pack["text"].startswith("# Dispute pack")

    # The analyst works the queue.
    over = next(c for c in queue["items"] if c["exception"] == "OVER_LIMIT")
    url = f"/api/cases/{over['id']}/actions"
    body = {"action": "file_dispute", "version": over["version"]}
    assert kam.post(url, json=body).status_code == 400  # not their job
    too_much = {**body, "amount": str(over["amount_deducted"] + 1)}
    assert analyst.post(url, json=too_much).status_code == 400
    done = ok(analyst.post(url, json=body))
    assert done["status"] == "dispute_filed"
    assert done["dispute"]["amount"] == over["disputable_amount"] > LIMIT
    assert analyst.post(url, json=body).status_code == 409  # stale version
    assert done["history"][0]["action"] == "opened"
    assert done["history"][-1]["action"] == "file_dispute"

    other = next(c for c in queue["items"] if c["id"] != over["id"])
    url = f"/api/cases/{other['id']}/actions"
    silent = {"action": "accept_deduction", "version": other["version"]}
    assert analyst.post(url, json=silent).status_code == 400  # needs a reason
    noted = ok(
        kam.post(url, json={"action": "add_note", "version": other["version"],
                            "note": "Retailer confirmed the display."})
    )  # fmt: skip
    ok(analyst.post(url, json={**silent, "version": noted["version"],
                               "note": "Proof received."}))  # fmt: skip

    # Outcomes go in the ledger.
    first = done["dispute"]["id"]
    won = ok(analyst.patch(f"/api/disputes/{first}", json={"status": "won"}))
    assert won["recovered_amount"] == won["amount"]
    assert (
        analyst.patch(f"/api/disputes/{first}", json={"status": "lost"}).status_code
        == 400
    )

    # A second live run files nothing twice and keeps every human decision.
    again = start(analyst, ids["out"], "live")
    assert again["summary"]["packs_written"] == 0
    assert ok(analyst.get(f"/api/disputes?dataset_id={ids['out']}"))["total"] == (
        filed + 1
    )
    after = ok(analyst.get(f"/api/cases/{other['id']}"))
    assert after["status"] == "accepted"
    assert ok(analyst.get(f"/api/cases?dataset_id={ids['out']}"))["total"] == held - 2

    # While a live run works from the ledger, nobody changes it.
    with world["app"].state.sessions.begin() as db:
        pending = Run(dataset_id=ids["out"], mode="live", status="running")
        db.add(pending)
    blocked = analyst.patch(f"/api/disputes/{first}", json={"status": "lost"})
    assert blocked.status_code == 409
    with world["app"].state.sessions.begin() as db:
        db.delete(db.get(Run, pending.id))

    # Evidence opens, and nothing outside the dataset does.
    item = done["detail"]["evidence"][0]
    shown = ok(
        analyst.get(f"/api/datasets/{ids['out']}/evidence", params={
            "source": item["source"], "id": item["id"]})
    )  # fmt: skip
    assert shown["id"] == item["id"]
    for source, ident in (("agreements", "../meta"), ("_key", "answer_key")):
        reply = analyst.get(
            f"/api/datasets/{ids['out']}/evidence",
            params={"source": source, "id": ident},
        )
        assert reply.status_code == 404

    # A settings change must be tested again before the next filing.
    ok(admin.put("/api/flow/steps/cap/settings", json={"values": {"cap": 5}}))
    state = ok(admin.get("/api/usecase"))
    assert state["live_enabled"] is False and state["stage"] == "draft"
    capped = start(analyst, ids["out"], "test")
    assert count(capped, "auto_filed") == 5
    ok(admin.delete("/api/flow/steps/cap/settings"))

    # Everything is on record.
    actions = {a["action"] for a in ok(admin.get("/api/audit?limit=200"))["items"]}
    assert {"run.started", "run.ok", "case.file_dispute", "dispute.won",
            "settings.updated", "usecase.live_on"} <= actions  # fmt: skip


def test_the_service_never_opens_the_answer_key() -> None:
    sources = [p.read_text("utf-8") for p in (ROOT / "service").rglob("*.py")]
    assert not any("answer_key" in s or "load_key" in s for s in sources)


def test_only_administrators_manage_users(world: dict[str, Any]) -> None:
    admin, analyst = world["admin"], world["analyst"]
    assert analyst.get("/api/users").status_code == 403
    new = {"email": "new@test.local", "name": "N", "role": "analyst", "password": "x"}
    assert admin.post("/api/users", json=new).status_code == 400  # too short
    made = ok(admin.post("/api/users", json={**new, "password": PASSWORD}), 201)
    ok(admin.patch(f"/api/users/{made['id']}", json={"active": False}))
    client = TestClient(world["app"], headers=HEADERS)
    reply = client.post(
        "/api/auth/login", json={"email": "new@test.local", "password": PASSWORD}
    )
    assert reply.status_code == 401
    assert Path(world["base"] / "app.db").is_file()
