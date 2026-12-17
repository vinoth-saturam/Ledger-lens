"""The Studio's routes, driven the way the screens drive them. No model, no Postgres."""

from __future__ import annotations

import csv
import datetime as dt
import io
import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Iterator
from email import message_from_bytes, policy
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("fastapi", reason="install the app extra: make setup")

import yaml  # noqa: E402
from alembic import command  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import delete, select, text  # noqa: E402

from contract.model import FakeModel, ModelError  # noqa: E402
from contract.store import Store  # noqa: E402
from service import (
    canvas_flow,
    lineage,
    notify,
    quality,
    reports,
    scorecard,
    security,
    studio,
    studio_api,
)  # noqa: E402
from service.config import ROOT, Config, Email, from_env  # noqa: E402
from service.db import make_engine, make_sessions  # noqa: E402
from service.main import create_app  # noqa: E402
from service.manage import alembic_config, create_user, migrate  # noqa: E402
from service.models import (  # noqa: E402
    OPEN_CASE_STATUSES,
    AuditEntry,
    Case,
    Dispute,
    Run,
    RunCompliance,
    RunFinding,
    RunSalesLift,
    RunStep,
    UseCase,
)
from usecase.run import run_usecase  # noqa: E402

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
    assert not keys & {
        "permissions",
        "guardrails",
        "hold_unclear",
        "hold_ambiguous_model_matches",
        "limit_param",
    }
    assert "INR 200,000" in catalog["intake"]["changeLimit"]


def test_a_card_taken_off_the_canvas_stays_off(world: dict[str, Any]) -> None:
    """The insight cards are added to an old canvas once; after its first save they are the
    person's to keep or delete, and a reload does not bring them back."""
    admin = world["admin"]
    catalog = ok(admin.get("/api/studio/workspace"))["catalog"]
    graph = catalog["graph"]
    keep = {"sg-semantic", "sg-proposals", "sg-approved", "sg-recommend"}
    nodes = [n for n in graph["nodes"] if n["type"] not in keep]
    gone = {n["id"] for n in graph["nodes"]} - {n["id"] for n in nodes}
    old = {
        "nodes": nodes,
        "edges": [
            e for e in graph["edges"] if e["from"] not in gone and e["to"] not in gone
        ],
    }
    spec = {
        "kind": "process-automation", "area": "commercial-finance", "values": {},
        "touched": [], "subjects": ["promotion-deductions"], "subjectsPicked": True,
        "title": "ShelfGuard", "owner": "", "graph": old, "createdAt": 2,
    }  # fmt: skip
    ok(admin.put("/api/studio/spec", json={"spec": spec, "version": 0}))
    shown = {n["type"] for n in activity(admin)["spec"]["graph"]["nodes"]}
    assert not (keep & shown)


def test_a_run_reports_its_plan_and_how_each_step_ended(world: dict[str, Any]) -> None:
    """The screens show every step waiting, then running, then done: the run says which steps
    it takes, in order, and how each one ended."""
    admin, analyst = world["admin"], world["analyst"]
    catalog = ok(admin.get("/api/studio/workspace"))["catalog"]
    spec = {
        "kind": "process-automation", "area": "commercial-finance", "values": {},
        "touched": [], "subjects": ["promotion-deductions"], "subjectsPicked": True,
        "title": "ShelfGuard", "owner": "", "graph": catalog["graph"], "createdAt": 3,
    }  # fmt: skip
    ok(admin.put("/api/studio/spec", json={"spec": spec, "version": 0}))
    ok(analyst.post("/api/studio/test-run"), 202)
    run = activity(admin)["testRuns"][0]
    assert run["state"] == "ok", run["errors"]
    assert run["plan"][:3] == ["load", "parse", "extract"]
    assert set(run["ended"]) == set(run["plan"])
    assert set(run["ended"].values()) == {"ok"}
    ident = activity(admin)["spec"]["id"]
    available = ok(admin.get(f"/api/studio/reports/available?useCase={ident}"))[
        "reports"
    ]
    assert {"retailers", "agreements", "compliance", "sales"} <= {
        r["id"] for r in available
    }


def test_a_run_takes_only_the_cards_on_the_canvas(world: dict[str, Any]) -> None:
    """A card taken off the canvas does not run: what is drawn is what runs."""
    admin, analyst = world["admin"], world["analyst"]
    graph = ok(admin.get("/api/studio/workspace"))["catalog"]["graph"]
    off = {"sg-semantic", "sg-proposals", "sg-approved", "sg-recommend"}
    gone = {n["id"] for n in graph["nodes"] if n["type"] in off}
    drawn = {
        "nodes": [n for n in graph["nodes"] if n["id"] not in gone],
        "edges": [
            e for e in graph["edges"] if e["from"] not in gone and e["to"] not in gone
        ],
    }
    spec = {
        "kind": "process-automation", "area": "commercial-finance", "values": {},
        "touched": [], "subjects": ["promotion-deductions"], "subjectsPicked": True,
        "title": "ShelfGuard", "owner": "", "graph": drawn, "createdAt": 4,
    }  # fmt: skip
    ok(admin.put("/api/studio/spec", json={"spec": spec, "version": 0}))
    ok(analyst.post("/api/studio/test-run"), 202)
    run = activity(admin)["testRuns"][0]
    assert run["state"] == "ok", run["errors"]
    assert not {"semantic", "proposals", "approved", "recommend"} & set(run["plan"])


def test_every_block_on_the_canvas_says_why_it_is_used(world: dict[str, Any]) -> None:
    """With no model the reason comes from the block's own manifest, so every card has one."""
    admin = world["admin"]
    graph = ok(admin.get("/api/studio/workspace"))["catalog"]["graph"]
    spec = {
        "kind": "process-automation", "area": "commercial-finance", "values": {},
        "touched": [], "subjects": ["promotion-deductions"], "subjectsPicked": True,
        "title": "ShelfGuard", "owner": "", "graph": graph, "createdAt": 5,
    }  # fmt: skip
    ok(admin.put("/api/studio/spec", json={"spec": spec, "version": 0}))
    answer = ok(admin.get("/api/insights/why"))
    assert answer["scope"] == ["Commercial finance / Promotion deductions"]
    steps = {s["step"]: s["why"] for s in answer["steps"]}
    assert {"load", "route", "file"} <= set(steps)
    assert all(text.strip() for text in steps.values())


def test_core_blocks_are_offered_to_any_flow(world: dict[str, Any]) -> None:
    """blocks/layers.yaml's core blocks reach the Studio as block types the shipped flow does not use."""
    catalog = ok(world["admin"].get("/api/studio/workspace"))["catalog"]
    assert catalog["coreTypes"] == ["core-notify_email", "core-check_condition"]
    block = catalog["blockTypes"]["core-notify_email"]
    assert {f["key"] for f in block["fields"]} >= {"recipients", "when", "subject"}
    assert catalog["inputs"]["core-notify_email"] == {}  # connects after any step
    assert "core-notify_email" not in {n["type"] for n in catalog["graph"]["nodes"]}


def test_insight_blocks_are_offered_in_the_library(world: dict[str, Any]) -> None:
    """The semantic layer, KPI proposals and approved KPIs are block types the library lists,
    each with a card, ports and a flag for the required Email notify recipients."""
    catalog = ok(world["admin"].get("/api/studio/workspace"))["catalog"]
    assert catalog["insightTypes"] == [
        "sg-semantic",
        "sg-proposals",
        "sg-approved",
        "sg-recommend",
    ]
    assert all(t in catalog["blockTypes"] for t in catalog["insightTypes"])
    assert catalog["inputs"]["sg-proposals"] and catalog["outputs"]["sg-semantic"]
    recipients = next(
        f
        for f in catalog["blockTypes"]["core-notify_email"]["fields"]
        if f["key"] == "recipients"
    )
    assert recipients["required"] is True


def test_blocks_carry_the_types_typed_connections_check(world: dict[str, Any]) -> None:
    """The canvas connects two steps only if the data fits, so each block's manifest ports
    must reach it, and the shipped flow must be wirable by that rule."""
    catalog = ok(world["admin"].get("/api/studio/workspace"))["catalog"]
    inputs, outputs = catalog["inputs"], catalog["outputs"]
    pipeline = [t for t in catalog["blockTypes"] if t.startswith("sg-")]
    core = set(catalog["coreTypes"])
    assert set(inputs) == set(outputs) == set(pipeline) - {catalog["queueType"]} | core
    assert inputs["sg-match"]["agreements"][0] == "list[EffectiveTerms]"
    assert inputs["sg-load"] == {}  # reads tables, takes nothing from other steps

    # The flow's own steps in run order: every input is supplied by an earlier step,
    # by the same named type or by the same name in the same container, except the ones
    # only the second rules pass receives from the agent.
    node_type = {n["id"]: n["type"] for n in catalog["graph"]["nodes"]}
    after = {
        e["from"]: e["to"] for e in catalog["graph"]["edges"] if e["to"] != "queue"
    }
    order, at = [], after["trigger"]
    while at:
        order.append(node_type[at])
        at = after.get(at, "")
    only_later = {
        ("sg-rules", "store_overrides"),
        ("sg-rules", "handoffs"),
        ("sg-rules", "resolved"),
    }
    for i, step in enumerate(order):
        before = [p for t in order[:i] for p in outputs[t].items()]
        for name, (kind, _) in inputs[step].items():
            if (step, name) in only_later:
                continue
            fits = any(
                (k == kind and any(c.isupper() for c in k))
                or (n == name and k.split("[")[0] == kind.split("[")[0])
                for n, (k, _) in before
            )
            assert fits, f"{step} takes {name}: {kind}, nothing before it supplies it"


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
    before_waiting = report["waiting"]
    # The Assistant is given every waiting case, not only the boxes on the Report
    assert len(report["queue"]) == min(before_waiting, studio.QUEUE_LINES)
    assert any(c["held"] == "over the filing limit" for c in report["queue"])
    ok(
        analyst.post(
            f"/api/cases/{decision['id']}/actions",
            json={"action": decision["actions"][0], "version": decision["version"],
                  "note": "Approved in the report"},
        )
    )  # fmt: skip
    updated = activity(admin)["report"]
    left = updated["decisions"]
    assert updated["waiting"] == before_waiting - 1
    assert decision["id"] not in {d["id"] for d in left}
    with world["app"].state.sessions() as db:
        filed = db.scalar(select(Dispute).where(Dispute.case_id == int(decision["id"])))
        assert filed is not None and filed.status == "filed" and filed.pack_file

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


def test_kpi_definitions_match_what_is_computed() -> None:
    """graph/ontology.yaml words the KPIs; it must name exactly those the code builds."""
    kpis = studio.kpi_definitions()
    assert [k["name"] for k in kpis["report"]] == list(studio.KPIS)
    written = {
        table
        for path in (ROOT / "blocks").glob("*/block.py")
        for table in re.findall(r'"(kpi\.[a-z_]+)"', path.read_text("utf-8"))
    }
    # agreement_scope and promo_roi_scope are working tables (sales lift, ROI), not KPIs
    working = {"kpi.agreement_scope", "kpi.promo_roi_scope"}
    assert {k["table"] for k in kpis["run"]} == written - working
    # every figure a subject area names has its wording
    named = {k["name"] for k in kpis["areas"]} | set(studio.KPIS)
    for area in studio.business_areas([]):
        for subject in area["subjects"]:
            assert set(subject["kpis"]) <= named, subject["id"]


def test_two_business_areas_view_the_one_pipeline(world: dict[str, Any]) -> None:
    catalog = ok(world["admin"].get("/api/studio/workspace"))["catalog"]
    areas = {a["id"]: [s["id"] for s in a["subjects"]] for a in catalog["areas"]}
    assert areas == {
        "commercial-finance": [
            "shelfguard-report", "promotion-deductions", "dispute-recovery",
            "recovery-forecast", "promotion-roi", "promotion-pass-through",
            "revenue-opportunities",
        ],
        "key-account-management": [
            "promotion-agreements", "store-execution", "sales-performance",
            "promotion-reorder",
        ],
    }  # fmt: skip
    subjects = [s for a in catalog["areas"] for s in a["subjects"]]
    types = set(catalog["blockTypes"])
    assert all(
        s["blocks"] and {b["id"] for b in s["blocks"]} <= types for s in subjects
    )
    # the first subject area is the whole pipeline for deductions: the recovery forecast, the
    # promotion ROI and the revenue opportunities steps are subject areas of their own, so their
    # steps are not offered here
    optional = [
        "forecast",
        "roi",
        "anomaly",
        "visitplan",
        "score",
        "opportunities",
        "reorder",
        "passthrough",
    ]
    assert len(subjects[0]["blocks"]) == 19 and subjects[0]["needs"] == []
    assert not {f"sg-{s}" for s in optional} & {b["id"] for b in subjects[0]["blocks"]}
    assert catalog["optionalSteps"] == optional
    assert {f"sg-{s}" for s in optional} <= {
        n["type"] for n in catalog["graph"]["nodes"]
    }
    by_id = {x["id"]: x for x in subjects}
    # ShelfGuard Report is the statement's use case as one Subject Area, first in the library:
    # exactly the statement's steps, no KPI-insight cards, no business overview, and two reports
    # of its own: what the run decided and the checks behind the pass test
    statement = by_id["shelfguard-report"]
    assert subjects[0] is statement and statement["name"] == "ShelfGuard Report"
    assert [b["id"] for b in statement["blocks"]] == [
        f"sg-{s}" for s in studio.STATEMENT_STEPS
    ]
    assert statement["insights"] is False and statement["overview"] is False
    assert [r["id"] for r in statement["reports"]] == ["results", "validation"]
    # every other Subject Area is a business view and keeps its own reports
    assert "results" not in {
        r["id"] for s in subjects[1:] for r in s["reports"]
    } and "validation" not in {r["id"] for s in subjects[1:] for r in s["reports"]}
    assert all(
        s.get("insights", True) and s.get("overview", True) for s in subjects[1:]
    )

    def ids(key: str, sid: str) -> list[str]:
        return [b["id"] for b in by_id[sid][key]]

    # Store compliance needs the agreement steps too, not only the two that measure it
    assert ids("blocks", "store-execution") == ["sg-notes", "sg-kpis"]
    assert ids("needs", "store-execution") == [
        "sg-load", "sg-parse", "sg-extract", "sg-agreements",
    ]  # fmt: skip
    assert ids("blocks", "dispute-recovery") == [
        "sg-route", "sg-cap", "sg-file", "sg-rollback", "sg-outcomes",
    ]  # fmt: skip
    assert "sg-final" in ids("needs", "dispute-recovery")
    for x in subjects[1:]:
        assert not {b["id"] for b in x["blocks"]} & {b["id"] for b in x["needs"]}
    assert [k for s_ in subjects for k in s_["kpis"] if k == "Store compliance"] == [
        "Store compliance"
    ]  # fmt: skip
    assert by_id["store-execution"]["kpis"] == ["Store compliance"]
    assert ids("blocks", "sales-performance") == ["sg-kpis"]
    assert [r["id"] for r in by_id["sales-performance"]["reports"]] == ["sales"]
    assert ids("blocks", "promotion-roi") == ["sg-roi"]
    assert [r["id"] for r in by_id["promotion-roi"]["reports"]] == ["roi"]
    assert by_id["promotion-roi"]["kpis"] == [
        "Return on promotion fees", "Revenue missed by poor execution",
    ]  # fmt: skip
    assert by_id["promotion-pass-through"]["kpis"] == [
        "Fees that reached shoppers", "Not passed on to shoppers",
    ]  # fmt: skip
    assert ids("blocks", "promotion-reorder") == ["sg-reorder"]
    assert [r["id"] for r in by_id["promotion-reorder"]["reports"]] == ["reorder"]
    assert by_id["promotion-reorder"]["kpis"] == [
        "Units to reorder for extended promotions"
    ]
    shown = {r["id"] for s in subjects for r in s["reports"]}
    assert shown == set(reports.REPORTS) == set(studio.REPORT_TITLES)


def test_rupees_use_indian_grouping() -> None:
    assert studio.inr(100) == "₹100"
    assert studio.inr(12345678.4) == "₹1,23,45,678"


def test_scheme(tmp_path: Path) -> None:
    """The migrations apply to an empty database."""
    migrate(f"sqlite:///{tmp_path / 'new.db'}")


def new_use_case(world: dict[str, Any], created: int, **extra: Any) -> dict[str, Any]:
    admin = world["admin"]
    graph = ok(admin.get("/api/studio/workspace"))["catalog"]["graph"]
    spec = {
        "kind": "process-automation", "area": "commercial-finance", "values": {},
        "touched": [], "subjects": ["promotion-deductions"], "subjectsPicked": True,
        "title": f"Use case {created}", "owner": "Finance", "graph": graph,
        "createdAt": created, **extra,
    }  # fmt: skip
    reply: dict[str, Any] = ok(
        admin.put("/api/studio/spec", json={"spec": spec, "version": 0})
    )
    spec_saved: dict[str, Any] = reply["spec"]
    return spec_saved


def change(client: TestClient, ident: int, **changes: Any) -> dict[str, Any]:
    now = ok(client.get(f"/api/studio/activity?useCase={ident}"))
    reply: dict[str, Any] = ok(
        client.put(
            "/api/studio/spec",
            json={"spec": {**now["spec"], **changes}, "version": now["version"]},
        )
    )
    spec_saved: dict[str, Any] = reply["spec"]
    return spec_saved


def test_a_second_use_case_is_added_beside_the_first(world: dict[str, Any]) -> None:
    admin = world["admin"]
    first = new_use_case(world, 101)
    second = new_use_case(world, 102)
    assert first["id"] != second["id"]
    listed = {u["id"] for u in activity(admin)["useCases"]}
    assert {first["id"], second["id"]} <= listed

    # One live use case at a time on the same data; the first is left as it is.
    assert change(admin, first["id"], stage="live")["stage"] == "live"
    refused = change(admin, second["id"], stage="live")
    assert refused.get("stage", "draft") == "draft"
    assert "already live" in refused["history"][-1]["text"]
    mine = ok(admin.get(f"/api/studio/activity?useCase={second['id']}"))
    assert mine["liveRuns"] == [] and mine["testRuns"] == []

    # Run again without waiting for a schedule: nothing is filed twice.
    ok(admin.post(f"/api/studio/live-run?useCase={first['id']}"), 202)
    again = ok(admin.get(f"/api/studio/activity?useCase={first['id']}"))
    assert again["latest"]["mode"] == "live" and again["latest"]["filed"] == 0
    assert admin.post(f"/api/studio/live-run?useCase={second['id']}").status_code == 409
    change(admin, first["id"], stage="draft")


def test_one_step_can_be_run_and_looked_at(world: dict[str, Any]) -> None:
    admin = world["admin"]
    ident = new_use_case(world, 103)["id"]
    url = f"/api/studio/steps/match?useCase={ident}"
    assert ok(admin.get(url)) == {"detail": None}
    ok(admin.post(f"/api/studio/test-run?useCase={ident}&until=match"), 202)
    detail = ok(admin.get(url))["detail"]
    assert detail["status"] == "ok" and detail["run"]["mode"] == "step"
    assert detail["output"]["counts"]["matches"] > 0
    shown = detail["output"]["sample"]["matches"]
    assert len(shown) == 4 and shown[-1].endswith("more not shown")
    now = ok(admin.get(f"/api/studio/activity?useCase={ident}"))
    # A partial run is not a test run and gives no report.
    assert now["testRuns"] == [] and now["report"]["source"] is None
    assert ok(admin.get(f"/api/studio/steps/route?useCase={ident}"))["detail"] is None
    assert (
        admin.post(f"/api/studio/test-run?useCase={ident}&until=nope").status_code
        == 404
    )


def test_tables_and_set_up_never_show_secrets(world: dict[str, Any]) -> None:
    admin, analyst = world["admin"], world["analyst"]
    rows = ok(admin.get("/api/studio/tables/deductions"))
    assert rows["total"] == 600 and len(rows["rows"]) == 5
    assert admin.get("/api/studio/tables/_key").status_code == 404
    files = ok(admin.get("/api/studio/tables/agreements"))
    assert files["total"] >= 120 and files["rows"][0]["file"].endswith(".md")
    assert admin.get("/api/studio/tables/..").status_code == 404
    setup = ok(admin.get("/api/studio/configure"))
    assert "password" not in json.dumps(setup["email"]).replace("hasPassword", "")
    assert ok(analyst.get("/api/studio/configure"))["users"] == []
    assert ok(analyst.get("/api/studio/monitor"))["audit"] == []
    assert ok(admin.get("/api/studio/monitor"))["audit"]


def with_recipients(spec: dict[str, Any], *to: str) -> dict[str, Any]:
    graph: dict[str, Any] = spec["graph"]
    trigger = next(n for n in graph["nodes"] if n["type"] == "trigger")
    trigger["config"] = {**trigger["config"], "notify": list(to)}
    return graph


def test_a_live_run_tells_the_people_named(world: dict[str, Any]) -> None:
    admin = world["admin"]
    spec = new_use_case(world, 104)
    ident = spec["id"]
    assert admin.post(f"/api/studio/notify-test?useCase={ident}").status_code == 409
    change(admin, ident, graph=with_recipients(spec, "analyst@example.com"))
    sent = ok(admin.post(f"/api/studio/notify-test?useCase={ident}"))
    assert sent["status"] == "written" and "not sent" in sent["detail"]

    change(admin, ident, stage="live")
    note = ok(admin.get("/api/studio/monitor"))["notifications"][0]
    assert note["status"] == "written" and "disputes filed" in note["subject"]
    message = message_from_bytes(
        (world["base"] / "outbox" / note["file"]).read_bytes(), policy=policy.default
    )
    names = [part.get_filename() for part in message.iter_attachments()]
    assert len(names) == 1 and str(names[0]).endswith("_findings.csv")
    change(admin, ident, stage="draft")


def catalog_usecase() -> Any:
    from usecase.run import load_usecase

    return load_usecase(ROOT / "usecase" / "usecase.yaml")


def rows_of(report: dict[str, Any], section: str) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = next(
        s["rows"] for s in report["sections"] if s["id"] == section
    )
    return found


def test_the_reports_agree_with_the_run_and_the_ledger(world: dict[str, Any]) -> None:
    admin = world["admin"]
    ident = new_use_case(world, 105)["id"]
    empty = ok(admin.get(f"/api/studio/reports/compliance?useCase={ident}"))
    assert empty["sections"] == [] and "Nothing has run" in empty["empty"]
    ok(admin.post(f"/api/studio/test-run?useCase={ident}"), 202)
    assert change(admin, ident, stage="live")["stage"] == "live"
    ok(admin.post(f"/api/studio/live-run?useCase={ident}"), 202)

    def get(name: str) -> dict[str, Any]:
        found: dict[str, Any] = ok(
            admin.get(f"/api/studio/reports/{name}?useCase={ident}")
        )
        return found

    def detail(name: str, key: str) -> dict[str, Any]:
        found: dict[str, Any] = ok(
            admin.get(
                f"/api/studio/reports/{name}/detail",
                params={"key": key, "useCase": ident},
            )
        )
        return found

    with world["app"].state.sessions() as db:
        run = db.scalars(
            select(Run).where(Run.use_case_id == ident).order_by(Run.id.desc())
        ).first()
        assert run is not None
        findings = list(
            db.scalars(select(RunFinding).where(RunFinding.run_id == run.id))
        )
        disputes = list(db.scalars(select(Dispute)))
        open_cases = list(
            db.scalars(select(Case).where(Case.status.in_(OPEN_CASE_STATUSES)))
        )

    retailers = rows_of(get("retailers"), "retailers")
    assert sum(r["deductions"] for r in retailers) == len(findings) == 600
    assert sum(r["disputable"] for r in retailers) == pytest.approx(
        float(sum(f.disputable_amount for f in findings))
    )
    assert sum(r["filed"] for r in retailers) == pytest.approx(
        float(sum(d.amount for d in disputes))
    )
    behind = detail("retailers", retailers[0]["_key"])["rows"]
    assert sum(r["disputable"] for r in behind) == pytest.approx(
        retailers[0]["disputable"]
    )

    ledger = rows_of(get("ledger"), "disputes")
    assert len(ledger) == len(disputes) > 0
    assert detail("ledger", ledger[0]["_key"])["text"].strip()

    queue = get("queue")
    assert len(rows_of(queue, "cases")) == len(open_cases) > 0
    assert sum(r["cases"] for r in rows_of(queue, "why")) == len(open_cases)
    assert detail("queue", rows_of(queue, "cases")[0]["_key"])["rows"]

    # Whatever the rules found below compliance, the report shows below threshold.
    months = {r["_key"]: r for r in rows_of(get("compliance"), "months")}
    low = [
        f
        for f in findings
        if f.reason == "below_compliance" and f.decided_by == "rules"
    ]
    assert low
    for f in low:
        found = [months[f"{a}|{f.month}"]["verdict"] for a in f.agreement_ids]
        assert "below threshold" in found, f.deduction_id
    thin = [f for f in findings if f.finding == "insufficient_evidence"]
    for f in thin:
        found = [months[f"{a}|{f.month}"]["verdict"] for a in f.agreement_ids]
        assert "not enough visits" in found, f.deduction_id
    key = f"{low[0].agreement_ids[0]}|{low[0].month}"
    stores = detail("compliance", key)["rows"]
    assert len(stores) == months[key]["stores"]
    assert (
        sum(1 for r in stores if r["result"] == "complies") == months[key]["complying"]
    )

    register = rows_of(get("agreements"), "agreements")
    assert len(register) == 120
    amended = next(r for r in register if "Monthly fee" in r["changed"])
    terms = detail("agreements", amended["_key"])["rows"]
    fee = next(r for r in terms if r["term"] == "Monthly fee")
    assert "_amend_" in fee["file"] and fee["quote"]
    assert all(r["file"] for r in terms)
    assert fee["value"].startswith("₹")

    sales_report = get("sales")
    assert "never decide" in sales_report["note"]
    lift = rows_of(sales_report, "lift")
    assert detail("sales", lift[0]["_key"])["rows"]

    for name in reports.REPORTS:
        reply = admin.get(f"/api/studio/reports/{name}.csv?useCase={ident}")
        assert reply.status_code == 200, name
        assert "attachment" in reply.headers["content-disposition"]
    exported = admin.get(f"/api/studio/reports/ledger.csv?useCase={ident}").text
    assert len(list(csv.reader(io.StringIO(exported)))) == len(ledger) + 1

    manager, stranger = world["account_manager"], TestClient(world["app"])
    assert manager.get("/api/studio/reports/ledger").status_code == 200
    assert stranger.get("/api/studio/reports/ledger").status_code == 401
    assert stranger.get("/api/studio/reports/ledger.csv").status_code == 401
    assert admin.get("/api/studio/reports/nothing").status_code == 404
    assert (
        admin.get("/api/studio/reports/compliance/detail?key=A999|2026-01").json()[
            "rows"
        ]
        == []
    )

    # A run made before the tables were kept says what to do instead of showing zeros.
    with world["app"].state.sessions.begin() as db:
        db.execute(delete(RunCompliance).where(RunCompliance.run_id == run.id))
        db.execute(delete(RunSalesLift).where(RunSalesLift.run_id == run.id))
    for name in ("compliance", "sales"):
        old = get(name)
        assert old["sections"] == [] and "Run the use case again" in old["empty"]
    change(admin, ident, stage="draft")


def test_the_steps_listed_for_an_area_are_enough_to_build_its_figures(
    tmp_path: Path, world: dict[str, Any]
) -> None:
    """Run only Store execution's steps and what it needs: the compliance table is built.
    Without the needed steps the same run fails, which is why they are listed."""
    spec = yaml.safe_load((ROOT / "usecase" / "usecase.yaml").read_text("utf-8"))
    spec.pop("results")
    spec["data_dir"] = str(
        world["base"] / "data" / "out"
    )  # made by the fixture, not by `make data`
    areas = studio.business_areas(
        [{"id": f"sg-{s['id']}"} for s in spec["steps"]],
        studio.upstream(catalog_usecase()),
    )
    store = next(
        s for a in areas for s in a["subjects"] if s["id"] == "store-execution"
    )
    keep = {b["id"].removeprefix("sg-") for b in store["needs"] + store["blocks"]}

    def build(wanted: set[str]) -> dict[str, Any]:
        mine = {**spec, "steps": [s for s in spec["steps"] if s["id"] in wanted]}
        path = tmp_path / "u.yaml"
        path.write_text(yaml.safe_dump(mine, sort_keys=False), "utf-8")
        seen: dict[str, Any] = {}

        def read(db: Any) -> None:
            try:
                seen["rows"] = db.query(
                    "SELECT count(*) n FROM kpi.agreement_month_compliance"
                )[0]["n"]
            except Exception:
                seen["rows"] = None

        result = run_usecase(
            path, model=None, write_record=False, log=lambda _: None, on_store=read,
            runs_dir=tmp_path,
        )  # fmt: skip
        return {"status": result.record.status, "rows": seen["rows"]}

    assert build(keep) == {"status": "ok", "rows": 675}
    assert build({"load", "notes", "kpis"})["status"] == "failed"


def test_a_step_run_keeps_no_report_tables(world: dict[str, Any]) -> None:
    admin = world["admin"]
    ident = new_use_case(world, 106)["id"]
    ok(admin.post(f"/api/studio/test-run?useCase={ident}&until=kpis"), 202)
    with world["app"].state.sessions() as db:
        run = db.scalars(select(Run).where(Run.use_case_id == ident)).one()
        assert run.status == "ok"
        assert not db.scalars(
            select(RunCompliance).where(RunCompliance.run_id == run.id)
        ).first()
    assert ok(admin.get(f"/api/studio/reports/compliance?useCase={ident}"))["empty"]


def test_exported_text_cannot_run_as_a_formula() -> None:
    report = {
        "sections": [
            {"id": "x", "columns": [{"key": "a", "label": "A", "type": "text"},
                                    {"key": "b", "label": "B", "type": "money"}],
             "rows": [{"a": "=HYPERLINK(1)", "b": -5.0}]},
        ]
    }  # fmt: skip
    text_out = reports.as_csv(report, None)
    assert text_out is not None and "'=HYPERLINK(1),-5.0" in text_out


def test_email_is_sent_only_when_switched_on_and_allowed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent: list[Any] = []
    monkeypatch.setattr(notify, "_send", lambda config, message: sent.append(message))
    url = f"sqlite:///{tmp_path / 'mail.db'}"
    migrate(url)
    email = Email(mode="smtp", host="mail.example.com", allow=("@example.com",))
    config = Config(database_url=url, outbox_root=tmp_path / "outbox", email=email)
    with make_sessions(make_engine(url)).begin() as db:

        def deliver(to: str, number: int) -> str:
            return notify.deliver(
                db, config, [to], "Hello", "Body", name=f"t{number}"
            ).status

        assert deliver("someone@elsewhere.org", 1) == "failed" and not sent
        assert deliver("not an address", 2) == "failed" and not sent
        assert deliver("a@example.com", 3) == "sent" and len(sent) == 1


def test_the_stored_use_case_survives_the_upgrade(tmp_path: Path) -> None:
    url = f"sqlite:///{tmp_path / 'old.db'}"
    command.upgrade(alembic_config(url), "0002")
    engine = make_engine(url)
    spec = {
        "title": "Kept",
        "stage": "live",
        "history": [{"at": 1, "text": "Went live"}],
    }
    with engine.begin() as db:
        db.execute(
            text(
                "insert into app_config (id, name, owner, setup_done, live_enabled, "
                "studio, studio_version, updated_at) values "
                "(1, 'Kept', 'Finance', 1, 1, :spec, 7, '2026-12-08 10:00:00')"
            ),
            {"spec": json.dumps(spec)},
        )
    migrate(url)
    with make_sessions(engine)() as db:
        kept = db.scalars(select(UseCase)).one()
        assert kept.spec == spec and kept.version == 7 and kept.live_enabled
        assert kept.name == "Kept" and kept.owner == "Finance"


def test_connections_fire_on_success_failure_or_completion() -> None:
    """Like Azure Data Factory's activity dependencies: the saved flow keeps one condition per connection."""
    nodes = [{"id": "t", "type": "trigger"}, {"id": "a", "type": "sg-load"}]

    def problems(*edges: dict[str, str]) -> list[str]:
        return studio.edge_problems({"nodes": nodes, "edges": list(edges)})

    assert problems({"from": "a", "to": "t", "port": "fail"}) == []
    assert problems({"from": "a", "to": "t", "port": "done"}) == []
    assert problems({"from": "a", "to": "t"}) == []  # no port: on success
    assert "use one of" in problems({"from": "a", "to": "t", "port": "later"})[0]
    assert "trigger" in problems({"from": "t", "to": "a", "port": "done"})[0]
    assert problems({"from": "t", "to": "a", "port": "out"}) == []


def with_notice(
    spec: dict[str, Any], after: str, port: str, **config: Any
) -> dict[str, Any]:
    """The saved flow with an Email notify card placed after a step, firing on `port`."""
    graph: dict[str, Any] = spec["graph"]
    model = next(n for n in graph["nodes"] if n["id"] == after)
    node = {
        **model,
        "id": f"core-notify_email-{port}",
        "type": "core-notify_email",
        "title": "Email notify",
        "x": model["x"] + 40,
        "y": model["y"] + 300,
        "config": config,
    }
    graph["nodes"].append(node)
    graph["edges"].append(
        {"id": f"e-{node['id']}", "from": after, "to": node["id"], "port": port}
    )
    return graph


def test_the_canvas_is_what_runs(world: dict[str, Any]) -> None:
    """A core card placed on the canvas runs after the step it follows, on the condition drawn."""
    admin = world["admin"]
    spec = new_use_case(world, 108)
    ident = spec["id"]
    # one card on success of the last step, one on failure of the first: only the first runs
    with_notice(spec, "outcomes", "out", recipients=["a@example.com"], when="always")
    graph = with_notice(spec, "load", "fail", recipients=["a@example.com"])
    change(admin, ident, graph=graph)
    ok(admin.post(f"/api/studio/test-run?useCase={ident}"), 202)
    with world["app"].state.sessions() as db:
        run = db.scalars(
            select(Run).where(Run.use_case_id == ident).order_by(Run.id.desc())
        ).first()
        assert run is not None and run.status == "ok", (run.errors, run.log[-1500:])
        steps = {
            s.step_id: s
            for s in db.scalars(select(RunStep).where(RunStep.run_id == run.id))
        }
    assert steps["core-notify_email-out"].status == "ok"
    assert steps["core-notify_email-out"].block == "notify_email"
    assert "would write" in " ".join(steps["core-notify_email-out"].notes)
    assert steps["core-notify_email-fail"].status == "skipped"
    # the pipeline itself ran as before
    assert steps["outcomes"].status == "ok" and steps["load"].status == "ok"


def test_a_card_not_reached_from_the_trigger_does_not_run(
    world: dict[str, Any],
) -> None:
    admin = world["admin"]
    spec = new_use_case(world, 109)
    ident = spec["id"]
    graph = with_notice(spec, "outcomes", "out", recipients=["a@example.com"])
    graph["edges"] = [e for e in graph["edges"] if e["to"] != "core-notify_email-out"]
    change(admin, ident, graph=graph)
    ok(admin.post(f"/api/studio/test-run?useCase={ident}"), 202)
    with world["app"].state.sessions() as db:
        run = db.scalars(
            select(Run).where(Run.use_case_id == ident).order_by(Run.id.desc())
        ).first()
        assert run is not None
        ran = {
            s.step_id
            for s in db.scalars(select(RunStep).where(RunStep.run_id == run.id))
        }
        assert "core-notify_email-out" not in ran and "outcomes" in ran


def test_every_subject_areas_starter_flow_can_be_wired(world: dict[str, Any]) -> None:
    """The Studio offers one starter flow per subject area: its steps and the steps that
    must run before them. Each must be wirable by the typed-connection rule."""
    catalog = ok(world["admin"].get("/api/studio/workspace"))["catalog"]
    inputs, outputs = catalog["inputs"], catalog["outputs"]
    node_type = {n["id"]: n["type"] for n in catalog["graph"]["nodes"]}
    after = {
        e["from"]: e["to"] for e in catalog["graph"]["edges"] if e["to"] != "queue"
    }
    order, at = [], after["trigger"]
    while at:
        order.append(node_type[at])
        at = after.get(at, "")
    only_later = {
        ("sg-rules", "store_overrides"),
        ("sg-rules", "handoffs"),
        ("sg-rules", "resolved"),
    }
    seen = 0
    for area in catalog["areas"]:
        for subject in area["subjects"]:
            wanted = {b["id"] for b in subject["blocks"] + subject["needs"]}
            steps = [t for t in order if t in wanted]
            assert steps, f"{subject['id']} has no steps"
            for i, step in enumerate(steps):
                before = [p for t in steps[:i] for p in outputs[t].items()]
                for name, (kind, _) in inputs[step].items():
                    if (step, name) in only_later:
                        continue
                    fits = any(
                        (k == kind and any(c.isupper() for c in k))
                        or (n == name and k.split("[")[0] == kind.split("[")[0])
                        for n, (k, _) in before
                    )
                    assert fits, (
                        f"{subject['id']}: {step} takes {name}: {kind}, nothing before it supplies it"
                    )
            seen += 1
    assert seen >= 2


def starter_graph(catalog: dict[str, Any], subject_id: str) -> dict[str, Any]:
    """The flow the Studio offers for a subject area: its steps and the ones before them, wired."""
    subject = next(
        s for a in catalog["areas"] for s in a["subjects"] if s["id"] == subject_id
    )
    wanted = {b["id"] for b in subject["blocks"] + subject["needs"]}
    nodes = {n["id"]: n for n in catalog["graph"]["nodes"]}
    after = {
        e["from"]: e["to"] for e in catalog["graph"]["edges"] if e["to"] != "queue"
    }
    order, at = [], after["trigger"]
    while at:
        order.append(at)
        at = after.get(at, "")
    ids = [i for i in order if nodes[i]["type"] in wanted]
    chain = ["trigger", *ids]
    return {
        "nodes": [nodes["trigger"], *(nodes[i] for i in ids)],
        "edges": [
            {"id": f"e{k}", "from": a, "to": b, "port": "out"}
            for k, (a, b) in enumerate(zip(chain, chain[1:], strict=False))
        ],
    }


@pytest.mark.parametrize("card", ["sg-forecast", "sg-roi"])
def test_an_optional_step_never_blocks_going_live(
    world: dict[str, Any], card: str
) -> None:
    """A canvas saved before an optional step existed has no card for it: not a drawing
    mistake, and leaving it out cuts no other step off the flow."""
    catalog = ok(world["admin"].get("/api/studio/workspace"))["catalog"]
    config = world["app"].state.config
    graph = catalog["graph"]
    assert studio.graph_problems(config, graph) == []

    gone = {n["id"] for n in graph["nodes"] if n["type"] == card}
    assert gone, f"the default canvas draws {card}"
    without = {
        "nodes": [n for n in graph["nodes"] if n["id"] not in gone],
        "edges": [
            e for e in graph["edges"] if e["from"] not in gone and e["to"] not in gone
        ],
    }
    assert studio.graph_problems(config, without) == []

    # Drawn but not wired in, it would never run: that is still refused
    unwired = {
        "nodes": graph["nodes"],
        "edges": [
            e for e in graph["edges"] if e["from"] not in gone and e["to"] not in gone
        ],
    }
    assert "not connected" in studio.graph_problems(config, unwired)[0]


def test_a_subject_areas_starter_flow_runs_but_cannot_go_live(
    world: dict[str, Any],
) -> None:
    admin = world["admin"]
    catalog = ok(admin.get("/api/studio/workspace"))["catalog"]
    graph = starter_graph(catalog, "promotion-agreements")
    assert len(graph["nodes"]) < len(catalog["graph"]["nodes"]) - 3
    config = world["app"].state.config
    assert studio.graph_problems(config, graph, full=False) == []
    assert "off or missing" in studio.graph_problems(config, graph)[0]

    ident = new_use_case(world, 110)["id"]
    change(admin, ident, graph=graph)
    ok(admin.post(f"/api/studio/test-run?useCase={ident}"), 202)
    with world["app"].state.sessions() as db:
        run = db.scalars(
            select(Run).where(Run.use_case_id == ident).order_by(Run.id.desc())
        ).first()
        assert run is not None
        assert run.status == "ok" and run.complete, (run.errors, run.log[-800:])
        assert "not the evaluated pipeline" in run.log
        ran = {
            s.step_id
            for s in db.scalars(select(RunStep).where(RunStep.run_id == run.id))
        }
    assert ran == {n["id"] for n in graph["nodes"] if n["type"] != "trigger"}


def test_the_recommendations_card_works_on_a_subject_areas_small_canvas(
    world: dict[str, Any],
) -> None:
    """Promotion agreements draws no semantic layer and no KPI card. The advice needs neither: it
    reads the terms the run worked out, also when asked for again or not wired straight from them."""
    admin, config = world["admin"], world["app"].state.config
    catalog = ok(admin.get("/api/studio/workspace"))["catalog"]
    graph = starter_graph(catalog, "promotion-agreements")
    card = next(n for n in catalog["graph"]["nodes"] if n["id"] == "recommend")

    def wired(source: str) -> dict[str, Any]:
        edge = {"id": "adv", "from": source, "to": "recommend", "port": "out"}
        return {"nodes": [*graph["nodes"], card], "edges": [*graph["edges"], edge]}

    spec = {
        **_finance_spec(wired("agreements"), 7711),
        "area": "key-account-management", "subjects": ["promotion-agreements"],
    }  # fmt: skip
    assert studio.graph_problems(config, spec["graph"], full=False) == []
    ok(admin.put("/api/studio/spec", json={"spec": spec, "version": 0}))
    ident = activity(admin)["spec"]["id"]
    ok(admin.post(f"/api/studio/test-run?useCase={ident}"), 202)
    with world["app"].state.sessions() as db:
        run = db.scalars(
            select(Run).where(Run.use_case_id == ident).order_by(Run.id.desc())
        ).first()
        assert run is not None and run.status == "ok", run and run.log[-800:]
    url = f"/api/insights/recommendations?useCase={ident}"
    (mine,) = ok(admin.get(url))["areas"]
    assert mine["areaKey"] == "key-account-management/promotion-agreements"
    assert "agreements with" in mine["reading"]
    data = [i for i in mine["items"] if i["kind"] == "data"]
    assert data and {f["table"] for i in data for f in i["evidence"]} == {"agreements"}
    asked = ok(admin.post(url), 202)["runId"]
    with world["app"].state.sessions() as db:
        assert db.get(Run, asked).status == "ok"
    fed = lineage.feed(config, wired("load"), "recommend", {"agreements"})
    into = {e["from"] for e in fed["edges"] if e["to"] == "recommend"}
    assert into == {"load", "agreements"}


def test_pipeline_steps_follow_each_other_on_success_only() -> None:
    nodes = [
        {"id": "t", "type": "trigger"},
        {"id": "a", "type": "sg-load"},
        {"id": "b", "type": "sg-parse"},
        {"id": "n", "type": "core-notify_email"},
    ]
    late = {"nodes": nodes, "edges": [{"from": "a", "to": "b", "port": "done"}]}
    alert = {"nodes": nodes, "edges": [{"from": "a", "to": "n", "port": "fail"}]}
    assert "success only" in studio.edge_problems(late)[0]
    assert studio.edge_problems(alert) == []


def test_only_the_kinds_with_blocks_are_offered(world: dict[str, Any]) -> None:
    catalog = ok(world["admin"].get("/api/studio/workspace"))["catalog"]
    assert catalog["kinds"] == ["process-automation"]


def test_an_email_card_does_the_telling_so_nobody_is_emailed_twice(
    world: dict[str, Any],
) -> None:
    admin = world["admin"]
    spec = new_use_case(world, 111)
    ident = spec["id"]
    graph = with_notice(
        spec, "outcomes", "done", recipients=["card@example.com"], subject="Card mail"
    )
    with_recipients(spec, "trigger@example.com")  # the old setting, on the same flow
    change(admin, ident, graph=graph)
    change(admin, ident, stage="live")
    subjects = [
        n["subject"] for n in ok(admin.get("/api/studio/monitor"))["notifications"]
    ]
    # the card's email is there once; the Trigger's "N disputes filed" email did not go out
    assert subjects.count("Card mail") == 1
    assert subjects[0] == "Card mail"
    card = ok(admin.get("/api/studio/monitor"))["notifications"][0]
    assert (
        card["status"] == "written"
        and (world["base"] / "outbox" / card["file"]).is_file()
    )
    change(admin, ident, stage="draft")


def test_a_saved_canvas_without_the_self_check_gets_its_card(
    world: dict[str, Any],
) -> None:
    """A canvas saved before the self-check step existed shows it between the citation check
    and the routing, and a test run of that canvas still works (the route step reads it)."""
    admin, analyst = world["admin"], world["analyst"]
    graph = ok(admin.get("/api/studio/workspace"))["catalog"]["graph"]
    gone = {n["id"] for n in graph["nodes"] if n["type"] == "sg-selfcheck"}
    assert gone  # the starting canvas has it
    nodes = [n for n in graph["nodes"] if n["id"] not in gone]
    edges = [e for e in graph["edges"] if e["from"] not in gone and e["to"] not in gone]
    edges.append({"from": "verify", "to": "route"})
    old = {"nodes": nodes, "edges": edges}
    spec = {
        "kind": "process-automation", "area": "commercial-finance", "values": {},
        "touched": [], "subjects": ["promotion-deductions"], "subjectsPicked": True,
        "title": "ShelfGuard", "owner": "", "graph": old, "createdAt": 6,
    }  # fmt: skip
    ok(admin.put("/api/studio/spec", json={"spec": spec, "version": 0}))
    shown = activity(admin)["spec"]["graph"]
    assert "sg-selfcheck" in {n["type"] for n in shown["nodes"]}
    pairs = {(e["from"], e["to"]) for e in shown["edges"]}
    assert ("verify", "selfcheck") in pairs and ("selfcheck", "route") in pairs
    assert ("verify", "route") not in pairs
    ok(analyst.post("/api/studio/test-run"), 202)
    run = activity(admin)["testRuns"][0]
    assert run["state"] == "ok", run["errors"]
    assert "selfcheck" in run["plan"]


def test_the_recovery_forecast_is_a_subject_area_with_its_own_flow_and_report(
    world: dict[str, Any],
) -> None:
    """A Subject Area of Commercial finance: its flow repeats every step the forecast needs, and
    its report lists each held case with an amount, a confidence and a reason."""
    admin, analyst = world["admin"], world["analyst"]
    catalog = ok(admin.get("/api/studio/workspace"))["catalog"]
    area = next(a for a in catalog["areas"] if a["id"] == "commercial-finance")
    subject = next(s for s in area["subjects"] if s["id"] == "recovery-forecast")
    assert [b["id"] for b in subject["blocks"]] == ["sg-forecast"]
    needs = {b["id"] for b in subject["needs"]}
    assert {"sg-load", "sg-rules", "sg-selfcheck", "sg-route", "sg-cap"} <= needs
    assert [r["id"] for r in subject["reports"]] == ["forecast", "queue"]
    spec = {
        "kind": "process-automation", "area": "commercial-finance", "values": {},
        "touched": [], "subjects": ["promotion-deductions"], "subjectsPicked": True,
        "title": "ShelfGuard", "owner": "", "graph": catalog["graph"], "createdAt": 7,
    }  # fmt: skip
    ok(admin.put("/api/studio/spec", json={"spec": spec, "version": 0}))
    ok(analyst.post("/api/studio/test-run"), 202)
    run = activity(admin)["testRuns"][0]
    assert run["state"] == "ok", run["errors"]
    assert "forecast" in run["plan"]
    report = ok(admin.get("/api/studio/reports/forecast"))
    assert report["title"] == "Recovery forecast"
    cases = next(s for s in report["sections"] if s["id"] == "cases")["rows"]
    assert cases and all(r["explanation"] and r["range"] for r in cases)
    assert {r["confidence"] for r in cases} <= {"High", "Medium", "Low"}
    assert [r["expected"] for r in cases] == sorted(
        (r["expected"] for r in cases), reverse=True
    )
    stats = {s["label"]: s["value"] for s in report["stats"]}
    assert stats["Held cases"] == len(cases)


def _starter_flow(
    catalog: dict[str, Any], area_id: str, subject_id: str
) -> dict[str, Any]:
    """The starter flow of a subject area as the front end draws it: the steps that make its figures
    and the ones that must run before them, in run order, one after the other."""
    area = next(a for a in catalog["areas"] if a["id"] == area_id)
    subject = next(s for s in area["subjects"] if s["id"] == subject_id)
    want = {b["id"] for b in subject["needs"] + subject["blocks"]}
    graph = catalog["graph"]
    kind = {n["id"]: n["type"] for n in graph["nodes"]}
    ids = list(
        dict.fromkeys(e["to"] for e in graph["edges"] if kind.get(e["to"]) in want)
    )
    nodes = [n for n in graph["nodes"] if n["id"] in ids or n["type"] == "trigger"]
    edges = [{"from": "trigger", "to": ids[0]}]
    edges += [{"from": a, "to": b} for a, b in zip(ids, ids[1:], strict=False)]
    return {"nodes": nodes, "edges": edges}


def test_a_subject_areas_starter_flow_includes_the_steps_whose_tables_it_reads(
    world: dict[str, Any],
) -> None:
    """The finding rules read the compliance tables without taking them as an input, so a flow that
    reaches the rules must also carry the steps that build those tables, and then runs to the end."""
    admin, analyst = world["admin"], world["analyst"]
    catalog = ok(admin.get("/api/studio/workspace"))["catalog"]
    area = next(a for a in catalog["areas"] if a["id"] == "commercial-finance")
    forecast = next(s for s in area["subjects"] if s["id"] == "recovery-forecast")
    assert {"sg-notes", "sg-kpis"} <= {b["id"] for b in forecast["needs"]}
    spec = {
        "kind": "process-automation", "area": "commercial-finance", "values": {},
        "touched": [], "subjects": ["recovery-forecast"], "subjectsPicked": True,
        "title": "Recovery forecast", "owner": "",
        "graph": _starter_flow(catalog, "commercial-finance", "recovery-forecast"),
        "createdAt": 8,
    }  # fmt: skip
    ok(admin.put("/api/studio/spec", json={"spec": spec, "version": 0}))
    ok(analyst.post("/api/studio/test-run"), 202)
    run = activity(admin)["testRuns"][0]
    assert run["state"] == "ok", (run["errors"], run["ended"])
    assert set(run["ended"].values()) == {"ok"} and "forecast" in run["plan"]
    # A smaller flow keeps no findings, yet its forecast reaches the report
    report = ok(admin.get("/api/studio/reports/forecast"))
    cases = next(s for s in report["sections"] if s["id"] == "cases")["rows"]
    assert cases and all(r["retailer"] and r["month"] for r in cases)
    detail = ok(
        admin.get(f"/api/studio/reports/forecast/detail?key={cases[0]['deduction']}")
    )
    assert detail["rows"] and "Next step" in detail["text"]


def test_a_canvas_without_the_optional_steps_still_gives_findings_and_figures(
    world: dict[str, Any],
) -> None:
    """The recovery forecast and the promotion ROI are Subject Areas of their own, so a new use case's
    canvas leaves them out. It is still the whole pipeline: its findings, KPIs, trend and breakdowns
    reach the Report. A flow that lacks a required step is still a smaller flow, with no findings."""
    admin, analyst = world["admin"], world["analyst"]
    catalog = ok(admin.get("/api/studio/workspace"))["catalog"]
    graph = catalog["graph"]
    optional = {
        n["id"]
        for n in graph["nodes"]
        if n["type"].removeprefix("sg-") in studio.OPTIONAL_STEPS
    }
    assert optional == set(studio.OPTIONAL_STEPS)
    default = {
        "nodes": [n for n in graph["nodes"] if n["id"] not in optional],
        "edges": [
            e
            for e in graph["edges"]
            if e["from"] not in optional and e["to"] not in optional
        ],
    }
    assert not studio.partial_flow(world["app"].state.config, default)
    spec = {
        "kind": "process-automation", "area": "commercial-finance", "values": {},
        "touched": [], "subjects": ["promotion-deductions"], "subjectsPicked": True,
        "title": "Promotion deductions", "owner": "", "graph": default, "createdAt": 22,
    }  # fmt: skip
    ok(admin.put("/api/studio/spec", json={"spec": spec, "version": 0}))
    ok(analyst.post("/api/studio/test-run"), 202)
    run = activity(admin)["testRuns"][0]
    assert run["state"] == "ok", (run["errors"], run["ended"])
    assert not set(studio.OPTIONAL_STEPS) & set(run["plan"])
    report = activity(admin)["report"]
    assert report["periods"]["week"]["labels"], "no figures: the run kept no findings"
    # The Overview's cards are the KPIs the service measured, named with the series, so they do not
    # depend on which Subject Area the library lists first
    for period in report["periods"].values():
        assert period["kpis"] == list(studio.KPIS)
        assert len(period["series"]) == len(period["compare"]) == len(studio.KPIS)
    assert report["decisions"] or report["waiting"] is not None

    # Without a required step it is a smaller flow
    short = {
        "nodes": [n for n in default["nodes"] if n["id"] != "verify"],
        "edges": [
            e for e in default["edges"] if e["from"] != "verify" and e["to"] != "verify"
        ],
    }
    assert studio.partial_flow(world["app"].state.config, short)


def test_shelfguard_report_runs_the_statements_steps_and_reports_the_run_and_its_checks(
    world: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first Subject Area is the statement's own use case: a run of exactly its steps, a Results
    report that is what Runs, Results shows, and a Validation report that holds the checks made on the
    run itself and the pass test `make eval` wrote to research/scorecard.md (never the answer key)."""
    admin, analyst = world["admin"], world["analyst"]
    catalog = ok(admin.get("/api/studio/workspace"))["catalog"]
    spec = {
        "kind": "process-automation", "area": "commercial-finance", "values": {},
        "touched": [], "subjects": ["shelfguard-report"], "subjectsPicked": True,
        "title": "ShelfGuard Report", "owner": "",
        "graph": _starter_flow(catalog, "commercial-finance", "shelfguard-report"),
        "createdAt": 31,
    }  # fmt: skip
    ok(admin.put("/api/studio/spec", json={"spec": spec, "version": 0}))
    ok(analyst.post("/api/studio/test-run"), 202)
    run = activity(admin)["testRuns"][0]
    assert run["state"] == "ok", (run["errors"], run["ended"])
    # only the statement's six stages ran: no KPI-insight step, none of the report-only steps
    assert set(run["plan"]) == set(studio.STATEMENT_STEPS)
    assert not {
        "semantic",
        "proposals",
        "approved",
        "recommend",
        *studio.OPTIONAL_STEPS,
    } & set(run["plan"])

    # a scorecard as `make eval` writes it, for a dataset other than this run's
    card = tmp_path / "scorecard.md"
    card.write_text(
        "# Scorecard\n\n- Data: `data/out`\n- Generated: 2026-12-12 20:29 UTC\n"
        "- Statement 3, seed 7; results statement 3\n\n## Pass test\n\n"
        "| Line | Value | Need | Result |\n|---|---|---|---|\n"
        "| Right agreement_ids | 100.0% | >= 90% | PASS |\n"
        "| Valid deductions filed automatically | 0 | 0 | PASS |\n"
        "| Planted filed automatically | 40.0% | >= 60% | FAIL |\n",
        "utf-8",
    )
    monkeypatch.setattr(scorecard, "SCORECARD", card)

    available = {
        r["id"] for r in ok(admin.get("/api/studio/reports/available"))["reports"]
    }
    assert {"results", "validation"} <= available

    results = ok(admin.get("/api/studio/reports/results"))
    assert results["title"] == "Run results"
    stats = {s["label"]: s["value"] for s in results["stats"]}
    every = rows_of(results, "results")
    assert stats["Deductions"] == len(every) == 600
    routes = {r["route"]: r["deductions"] for r in rows_of(results, "routes")}
    assert sum(routes.values()) == 600
    assert stats["Filed automatically"] == routes["Filed automatically"]
    assert stats["Held for the analyst"] == routes["Analyst queue"]
    assert {r["finding"] for r in every} <= {
        "valid", "invalid", "partial", "no agreement", "insufficient evidence",
    }  # fmt: skip
    assert all(
        r["finding"] == "valid" for r in every if r["route"] == "Nothing to dispute"
    )
    # an automatic filing has a calculation and cites its evidence, which the detail lays out
    filed = next(r for r in every if r["route"] == "Filed automatically")
    behind = ok(admin.get(f"/api/studio/reports/results/detail?key={filed['_key']}"))
    assert behind["text"] and behind["rows"]
    assert any(e["source"] == "agreements" for e in behind["rows"])
    assert admin.get("/api/studio/reports/results/detail?key=D9999").status_code == 404

    validation = ok(admin.get("/api/studio/reports/validation"))
    assert validation["title"] == "Validation"
    checks = rows_of(validation, "checks")
    assert len(checks) >= 8
    # a clean run breaks none of the statement's rules, and the check is not a stub
    assert {c["result"] for c in checks} == {"Pass"}, checks
    assert all(c["broken"] == 0 for c in checks)
    names = " ".join(c["check"] for c in checks)
    assert "Valid deductions filed automatically" in names and "filing limit" in names
    # the scorecard's pass test is shown as written, and is plainly another dataset's
    pass_test = rows_of(validation, "scorecard-pass-test")
    assert [r["c3"] for r in pass_test] == ["PASS", "PASS", "FAIL"]
    text = next(
        s["text"] for s in validation["sections"] if s["id"] == "scorecard-pass-test"
    )
    assert "seed 7" in text and "this run is on seed 42" in text
    stats = {s["label"]: s["value"] for s in validation["stats"]}
    assert stats["Checks failed"] == 0 and stats["Pass-test lines met (of 3)"] == 2
    # the research comparisons are not validation
    assert not any("matching" in s["title"].lower() for s in validation["sections"])

    # a missing scorecard is said, and the run's own checks still show
    monkeypatch.setattr(scorecard, "SCORECARD", tmp_path / "none.md")
    again = ok(admin.get("/api/studio/reports/validation"))
    assert "make eval" in again["note"] and rows_of(again, "checks")
    assert [s["id"] for s in again["sections"]] == ["checks"]

    for name in ("results", "validation"):
        reply = admin.get(f"/api/studio/reports/{name}.csv")
        assert reply.status_code == 200, name
    exported = admin.get("/api/studio/reports/results.csv").text
    assert len(list(csv.reader(io.StringIO(exported)))) == 601


def test_the_validation_checks_catch_a_run_that_breaks_the_statements_rules() -> None:
    """Each check fires on exactly the finding that breaks its rule: none is a stub that always passes."""
    from decimal import Decimal
    from types import SimpleNamespace

    def finding(**over: Any) -> RunFinding:
        base: dict[str, Any] = {
            "deduction_id": "D1", "finding": "invalid", "reason": "duplicate",
            "disputable_amount": Decimal("1000"), "amount_deducted": Decimal("1000"),
            "route": "auto_filed", "agreement_ids": ["A001"],
            "evidence": [
                {"source": "deductions", "id": "D1"},
                {"source": "agreements", "id": "A001"},
                {"source": "deductions", "id": "D0"},
            ],
        }  # fmt: skip
        return RunFinding(**{**base, **over})

    ctx: Any = SimpleNamespace(
        dataset=SimpleNamespace(
            filing_limit=Decimal("200000"), row_counts={"deductions": 9}
        )
    )

    def broken(prefix: str, *items: RunFinding) -> int | None:
        found = [
            c
            for c in reports._checks(ctx, list(items))
            if c["check"].startswith(prefix)
        ]
        assert len(found) == 1, prefix
        return found[0]["broken"]  # type: ignore[no-any-return]

    clean = reports._checks(ctx, [finding()])
    # only the dataset-size check fails (9 rows expected, 1 given); the other eleven pass
    assert {c["check"]: c["result"] for c in clean}[
        "Deductions of the dataset missing from the results"
    ] == "Fail"
    assert [c["broken"] for c in clean if "missing from" not in c["check"]] == [0] * 11
    # invalid is the whole deduction; partial may be less
    short = finding(disputable_amount=Decimal("900"))
    assert broken("Invalid findings not disputed for the full", short) == 1
    assert (
        broken(
            "Invalid findings not disputed for the full",
            finding(
                finding="partial", reason="over_fee", disputable_amount=Decimal("1")
            ),
        )
        == 0
    )
    assert broken("Invalid or partial findings neither", finding(route="none")) == 1
    assert broken("Invalid or partial findings neither", finding(route="analyst")) == 0
    thin = finding(
        finding="insufficient_evidence", reason="", disputable_amount=Decimal(0)
    )
    assert broken("No-agreement or insufficient-evidence", thin) == 1
    assert broken("No-agreement or insufficient-evidence", finding(finding="no_agreement", route="analyst")) == 0  # fmt: skip
    # the deciding item: the earlier deduction for a duplicate, a visit for below compliance
    own_only = [{"source": "deductions", "id": "D1"}, {"source": "agreements", "id": "A001"}]  # fmt: skip
    assert broken("Automatic filings without their deciding", finding(evidence=own_only)) == 1  # fmt: skip
    low = finding(reason="below_compliance", evidence=own_only)
    assert broken("Automatic filings without their deciding", low) == 1
    seen = [*own_only, {"source": "visits", "id": "V1"}]
    assert broken("Automatic filings without their deciding", finding(reason="below_compliance", evidence=seen)) == 0  # fmt: skip
    over = finding(finding="partial", reason="over_fee", disputable_amount=Decimal("1"), evidence=own_only)  # fmt: skip
    assert broken("Automatic filings without their deciding", over) == 0

    valid = finding(finding="valid", reason="", disputable_amount=Decimal(0))
    assert broken("Valid deductions filed automatically", valid) == 1
    assert (
        broken("Automatic filings over", finding(disputable_amount=Decimal("200001")))
        == 1
    )
    assert (
        broken("Automatic filings over", finding(disputable_amount=Decimal("200000")))
        == 0
    )
    assert broken("Automatic filings that do not cite", finding(evidence=[])) == 1
    assert broken("Automatic filings that are not", valid) == 1
    none = finding(finding="no_agreement", route="analyst")
    assert broken("Valid, no-agreement", none) == 1
    zero = finding(finding="partial", disputable_amount=Decimal(0), route="analyst")
    assert broken("Invalid or partial findings with no", zero) == 1
    assert broken("Deductions without a known route", finding(route="elsewhere")) == 1
    bare: Any = SimpleNamespace(
        dataset=SimpleNamespace(filing_limit=None, row_counts={})
    )
    assert {c["result"] for c in reports._checks(bare, [finding()])} >= {"Not checked"}


def test_promotion_roi_is_a_subject_area_with_its_own_flow_and_report(
    world: dict[str, Any],
) -> None:
    """A Subject Area of Commercial finance: its flow repeats every step the ROI needs and runs
    the ROI step after the compliance step it reads; its report says what to do with each
    agreement, with the calculation and evidence behind it."""
    admin, analyst = world["admin"], world["analyst"]
    catalog = ok(admin.get("/api/studio/workspace"))["catalog"]
    area = next(a for a in catalog["areas"] if a["id"] == "commercial-finance")
    subject = next(s for s in area["subjects"] if s["id"] == "promotion-roi")
    assert [b["id"] for b in subject["blocks"]] == ["sg-roi"]
    assert {"sg-load", "sg-agreements", "sg-kpis"} <= {
        b["id"] for b in subject["needs"]
    }
    assert [r["id"] for r in subject["reports"]] == ["roi"]
    spec = {
        "kind": "process-automation", "area": "commercial-finance", "values": {},
        "touched": [], "subjects": ["promotion-roi"], "subjectsPicked": True,
        "title": "Promotion ROI", "owner": "",
        "graph": _starter_flow(catalog, "commercial-finance", "promotion-roi"),
        "createdAt": 21,
    }  # fmt: skip
    ok(admin.put("/api/studio/spec", json={"spec": spec, "version": 0}))
    ok(analyst.post("/api/studio/test-run"), 202)
    run = activity(admin)["testRuns"][0]
    assert run["state"] == "ok", (run["errors"], run["ended"])
    plan = run["plan"]
    assert "roi" in plan and plan.index("kpis") < plan.index("roi")
    assert "rules" not in plan  # no finding is made or changed on the way

    report = ok(admin.get("/api/studio/reports/roi"))
    assert report["title"] == "Promotion ROI"
    actions = next(s for s in report["sections"] if s["id"] == "actions")["rows"]
    rows = next(s for s in report["sections"] if s["id"] == "agreements")["rows"]
    assert rows and sum(a["agreements"] for a in actions) == len(rows)
    assert {r["action"] for r in rows} <= {
        "Extend", "Fix execution", "Renegotiate", "Keep", "Not enough data",
    }  # fmt: skip
    assert all(r["why"] and r["retailer"] for r in rows)
    stats = {s["label"]: s["value"] for s in report["stats"]}
    assert stats["Fees paid"] > 0 and stats["Agreements measured"] <= len(rows)
    detail = ok(admin.get(f"/api/studio/reports/roi/detail?key={rows[0]['agreement']}"))
    assert "incremental" in detail["text"]
    assert any(e["source"] == "agreements" for e in detail["rows"])
    available = ok(admin.get("/api/studio/reports/available"))["reports"]
    assert "roi" in {r["id"] for r in available}


def test_revenue_opportunities_is_a_subject_area_that_ranks_what_its_steps_found(
    world: dict[str, Any],
) -> None:
    """A Subject Area of Commercial finance rolling up the forecast, the ROI and the three revenue
    opportunities steps: its flow runs them after the filing steps, and its report ranks the rows
    with their evidence. Every amount is read from a step's output, none is made in the report."""
    admin, analyst = world["admin"], world["analyst"]
    catalog = ok(admin.get("/api/studio/workspace"))["catalog"]
    area = next(a for a in catalog["areas"] if a["id"] == "commercial-finance")
    subject = next(s for s in area["subjects"] if s["id"] == "revenue-opportunities")
    assert {b["id"] for b in subject["blocks"]} == {
        "sg-forecast", "sg-roi", "sg-anomaly", "sg-visitplan", "sg-score",
        "sg-opportunities",
    }  # fmt: skip
    assert {"sg-load", "sg-agreements", "sg-kpis", "sg-cap"} <= {
        b["id"] for b in subject["needs"]
    }
    assert [r["id"] for r in subject["reports"]] == ["opportunities"]
    # None of the five is drawn on the whole-pipeline canvas of Promotion deductions
    first = area["subjects"][0]
    assert not {"sg-anomaly", "sg-visitplan", "sg-score", "sg-opportunities"} & {
        b["id"] for b in first["blocks"]
    }
    spec = {
        "kind": "process-automation", "area": "commercial-finance", "values": {},
        "touched": [], "subjects": ["revenue-opportunities"], "subjectsPicked": True,
        "title": "Revenue opportunities", "owner": "",
        "graph": _starter_flow(catalog, "commercial-finance", "revenue-opportunities"),
        "createdAt": 23,
    }  # fmt: skip
    ok(admin.put("/api/studio/spec", json={"spec": spec, "version": 0}))
    ok(analyst.post("/api/studio/test-run"), 202)
    run = activity(admin)["testRuns"][0]
    assert run["state"] == "ok", (run["errors"], run["ended"])
    plan = run["plan"]
    assert {"anomaly", "visitplan", "score", "roi", "forecast", "opportunities"} <= set(
        plan
    )
    assert plan.index("cap") < plan.index("score") and plan.index("kpis") < plan.index(
        "visitplan"
    )

    report = ok(admin.get("/api/studio/reports/opportunities"))
    assert report["title"] == "Revenue opportunities"
    ranked = next(s for s in report["sections"] if s["id"] == "ranked")["rows"]
    assert ranked
    # Cash that can be claimed comes first, upside last; within a kind, the larger amount first
    order = [
        "Recover (expected)",
        "Stop losing (per month)",
        "At risk",
        "Earn more (per month)",
    ]
    positions = [order.index(r["kind"]) for r in ranked]
    assert positions == sorted(positions)
    for kind in order:
        worth = [r["worth"] for r in ranked if r["kind"] == kind]
        assert worth == sorted(worth, reverse=True)
    assert len(ranked) <= 8 * 6  # a handful of each source, not a row per agreement
    assert all(r["why"] and r["action"] and r["source"] and r["kind"] for r in ranked)
    kinds = {r["kind"] for r in ranked}
    assert "Recover (expected)" in kinds  # open disputes held for the analyst
    stats = {s["label"]: s["value"] for s in report["stats"]}
    assert stats["Cash to claim (expected)"] > 0
    # No dispute has been won or lost in this data set: the report says the rate is the starting one
    rates = next(s for s in report["sections"] if s["id"] == "rates")
    assert "starting rate" in rates["text"]
    # The headline is in the report, built from the rows; a model only writes it when one is set up
    headline = next(s for s in report["sections"] if s["id"] == "themes")["text"]
    assert "opportunities" in headline
    assert (
        "Built from the figures below" in headline or "Written by a model" in headline
    )
    assert all(r["basis"] == "Starting rate" for r in rates["rows"])
    # Every row opens onto the evidence behind it
    for row in ranked[:6]:
        detail = ok(
            admin.get(f"/api/studio/reports/opportunities/detail?key={row['_key']}")
        )
        assert detail["rows"], row["_key"]
    available = ok(admin.get("/api/studio/reports/available"))["reports"]
    assert "opportunities" in {r["id"] for r in available}


def test_a_saved_revenue_opportunities_canvas_without_the_ranking_card_gets_it_and_reports(
    world: dict[str, Any],
) -> None:
    """A canvas saved before the ranking step existed (the other four are on it): the card is added,
    fed by each of them, the test run takes it, and the report has its figures, not an empty page."""
    admin, analyst = world["admin"], world["analyst"]
    catalog = ok(admin.get("/api/studio/workspace"))["catalog"]
    flow = _starter_flow(catalog, "commercial-finance", "revenue-opportunities")
    old = {
        "nodes": [n for n in flow["nodes"] if n["type"] != "sg-opportunities"],
        "edges": [
            e
            for e in flow["edges"]
            if e["to"] != "opportunities" and e["from"] != "opportunities"
        ],
    }
    assert "sg-score" in {n["type"] for n in old["nodes"]}
    spec = {
        "kind": "process-automation", "area": "commercial-finance", "values": {},
        "touched": [], "subjects": ["revenue-opportunities"], "subjectsPicked": True,
        "title": "Revenue opportunities (saved earlier)", "owner": "", "graph": old,
        "createdAt": 24,
    }  # fmt: skip
    ok(admin.put("/api/studio/spec", json={"spec": spec, "version": 0}))
    shown = activity(admin)["spec"]["graph"]
    added = next(n for n in shown["nodes"] if n["type"] == "sg-opportunities")
    fed = {e["from"] for e in shown["edges"] if e["to"] == added["id"]}
    assert {"score", "visitplan", "anomaly", "roi"} <= fed
    ok(analyst.post("/api/studio/test-run"), 202)
    run = activity(admin)["testRuns"][0]
    assert run["state"] == "ok", (run["errors"], run["ended"])
    assert "opportunities" in run["plan"]
    report = ok(admin.get("/api/studio/reports/opportunities"))
    stats = {s["label"]: s["value"] for s in report["stats"]}
    assert stats["Cash to claim (expected)"] > 0
    assert (
        stats["Promotion fees paid"] > 0
        and stats["Return on promotion fees"] is not None
    )
    themes = next(s for s in report["sections"] if s["id"] == "themes")["rows"]
    assert themes and all(
        r["worth"] > 0 and r["count"] > 0 and r["note"] for r in themes
    )
    # The first theme is the cash to claim; the upside comes last
    assert (
        themes[0]["kind"] == "Recover (expected)"
        or themes[0]["kind"] == "Stop losing (per month)"
    )
    assert themes[-1]["kind"] in ("Earn more (per month)", "At risk")


def test_a_ranking_card_that_is_off_is_left_off_and_a_missing_feeder_is_no_error(
    world: dict[str, Any],
) -> None:
    """Switching the card off is the person's choice and is kept; a canvas with the ranking card but
    only some of the steps it ranks still runs, the missing ones are simply not in the list."""
    admin, analyst = world["admin"], world["analyst"]
    catalog = ok(admin.get("/api/studio/workspace"))["catalog"]
    flow = _starter_flow(catalog, "commercial-finance", "revenue-opportunities")
    drop = {"roi", "anomaly", "forecast"}
    nodes = [n for n in flow["nodes"] if n["id"] not in drop]
    ids = [n["id"] for n in nodes if n["type"] != "trigger"]
    edges = [{"from": "trigger", "to": ids[0]}]
    edges += [{"from": a, "to": b} for a, b in zip(ids, ids[1:], strict=False)]
    spec = {
        "kind": "process-automation", "area": "commercial-finance", "values": {},
        "touched": [], "subjects": ["revenue-opportunities"], "subjectsPicked": True,
        "title": "Some of the steps", "owner": "", "graph": {"nodes": nodes, "edges": edges},
        "createdAt": 25,
    }  # fmt: skip
    ok(admin.put("/api/studio/spec", json={"spec": spec, "version": 0}))
    ok(analyst.post("/api/studio/test-run"), 202)
    run = activity(admin)["testRuns"][0]
    assert run["state"] == "ok", (run["errors"], run["ended"])
    assert "opportunities" in run["plan"] and not drop & set(run["plan"])
    report = ok(admin.get("/api/studio/reports/opportunities"))
    kinds = {
        r["kind"]
        for r in next(s for s in report["sections"] if s["id"] == "ranked")["rows"]
    }
    assert "Earn more (per month)" not in kinds  # no ROI step, so no promotion rows


def test_a_saved_starter_flow_without_a_prerequisite_gets_it_and_runs(
    world: dict[str, Any],
) -> None:
    """The Recovery forecast flow saved before the compliance steps were known to be needed: the
    cards are added in line before the finding rules, and the test run goes through."""
    admin, analyst = world["admin"], world["analyst"]
    catalog = ok(admin.get("/api/studio/workspace"))["catalog"]
    flow = _starter_flow(catalog, "commercial-finance", "recovery-forecast")
    gone = {n["id"] for n in flow["nodes"] if n["type"] in ("sg-notes", "sg-kpis")}
    assert gone == {"notes", "kpis"}
    nodes = [n for n in flow["nodes"] if n["id"] not in gone]
    ids = [n["id"] for n in nodes if n["type"] != "trigger"]
    edges = [{"from": "trigger", "to": ids[0]}]
    edges += [{"from": a, "to": b} for a, b in zip(ids, ids[1:], strict=False)]
    spec = {
        "kind": "process-automation", "area": "commercial-finance", "values": {},
        "touched": [], "subjects": ["recovery-forecast"], "subjectsPicked": True,
        "title": "Recovery forecast", "owner": "",
        "graph": {"nodes": nodes, "edges": edges}, "createdAt": 9,
    }  # fmt: skip
    ok(admin.put("/api/studio/spec", json={"spec": spec, "version": 0}))
    shown = activity(admin)["spec"]["graph"]
    assert {"sg-notes", "sg-kpis"} <= {n["type"] for n in shown["nodes"]}
    pairs = {(e["from"], e["to"]) for e in shown["edges"]}
    assert {("refs", "notes"), ("notes", "kpis"), ("kpis", "rules")} <= pairs
    assert ("refs", "rules") not in pairs
    ok(analyst.post("/api/studio/test-run"), 202)
    run = activity(admin)["testRuns"][0]
    assert run["state"] == "ok", (run["errors"], run["ended"])
    assert set(run["ended"].values()) == {"ok"}


def test_the_forecast_report_does_not_reuse_an_older_subject_areas_run(
    world: dict[str, Any],
) -> None:
    """A later run of another subject area's canvas must not inherit forecast figures."""
    admin, analyst = world["admin"], world["analyst"]
    catalog = ok(admin.get("/api/studio/workspace"))["catalog"]
    spec = {
        "kind": "process-automation", "area": "commercial-finance", "values": {},
        "touched": [], "subjects": ["promotion-deductions"], "subjectsPicked": True,
        "title": "ShelfGuard", "owner": "", "graph": catalog["graph"], "createdAt": 10,
    }  # fmt: skip
    ok(admin.put("/api/studio/spec", json={"spec": spec, "version": 0}))
    ok(analyst.post("/api/studio/test-run"), 202)
    first = ok(admin.get("/api/studio/reports/forecast"))
    assert first["sections"], first
    version = ok(admin.get("/api/studio/activity"))["version"]
    other = {
        **spec,
        "subjects": ["store-execution"],
        "graph": _starter_flow(catalog, "key-account-management", "store-execution"),
    }
    ok(admin.put("/api/studio/spec", json={"spec": other, "version": version}))
    assert activity(admin)["report"]["source"] is None
    assert ok(admin.get("/api/studio/reports/available"))["reports"] == []
    ok(analyst.post("/api/studio/test-run"), 202)
    assert "forecast" not in activity(admin)["testRuns"][0]["plan"]
    again = ok(admin.get("/api/studio/reports/forecast"))
    assert again["empty"] and again["sections"] == []
    assert "forecast" not in {
        item["id"] for item in ok(admin.get("/api/studio/reports/available"))["reports"]
    }
    assert activity(admin)["report"]["source"] is not None
    assert activity(admin)["report"]["periods"] == {}
    tweaked = json.loads(json.dumps(other))
    next(n for n in tweaked["graph"]["nodes"] if n["type"] == "trigger")["config"][
        "when"
    ] = "Every Monday, 07:00"
    before = activity(admin)["report"]["source"]
    assert before["current"] is True
    version = ok(admin.get("/api/studio/activity"))["version"]
    ok(admin.put("/api/studio/spec", json={"spec": tweaked, "version": version}))
    # A changed canvas keeps its Subject Area's last figures, marked as not current
    after = activity(admin)["report"]["source"]
    assert after["runId"] == before["runId"] and after["current"] is False
    assert "changed since" in ok(admin.get("/api/studio/reports/retailers"))["source"]
    made = ok(
        admin.post(
            "/api/insights/areas/commercial-finance/subjects",
            json={
                "name": "Report isolation",
                "description": "",
                "problem": "Check a separate subject area's report figures",
                "tables": ["clean.deductions"],
            },
        ),
        201,
    )
    version = ok(admin.get("/api/studio/activity"))["version"]
    changed = {**other, "subjects": [made["key"]]}
    ok(admin.put("/api/studio/spec", json={"spec": changed, "version": version}))
    assert activity(admin)["report"]["source"] is None
    assert ok(admin.get("/api/studio/reports/available"))["reports"] == []


def test_custom_subject_reports_keep_their_own_runs_when_canvases_match(
    world: dict[str, Any],
) -> None:
    """Copying the same blocks must not make two Subject Areas share report results."""
    admin, analyst = world["admin"], world["analyst"]
    subjects = []
    for name in ("First shared canvas", "Second shared canvas"):
        made = ok(
            admin.post(
                "/api/insights/areas/commercial-finance/subjects",
                json={
                    "name": name,
                    "description": "",
                    "problem": "Check separate runs",
                    "tables": ["clean.deductions"],
                },
            ),
            201,
        )
        subjects.append(made["key"])

    ident = new_use_case(world, 120, subjects=[subjects[0]])["id"]
    assert (
        ok(admin.get(f"/api/studio/activity?useCase={ident}"))["report"]["source"]
        is None
    )
    ok(analyst.post(f"/api/studio/test-run?useCase={ident}"), 202)
    first = ok(admin.get(f"/api/studio/activity?useCase={ident}"))["report"]["source"]
    assert first is not None

    change(admin, ident, subjects=[subjects[1]])
    assert (
        ok(admin.get(f"/api/studio/activity?useCase={ident}"))["report"]["source"]
        is None
    )
    ok(analyst.post(f"/api/studio/test-run?useCase={ident}"), 202)
    second = ok(admin.get(f"/api/studio/activity?useCase={ident}"))["report"]["source"]
    assert second is not None and second["runId"] != first["runId"]

    change(admin, ident, subjects=[subjects[0]])
    restored = ok(admin.get(f"/api/studio/activity?useCase={ident}"))["report"][
        "source"
    ]
    assert restored is not None and restored["runId"] == first["runId"]


def test_areas_a_person_added_are_offered_with_every_block_and_a_small_template() -> (
    None
):
    blocks = [
        {"id": f"sg-{s}", "name": s, "type": "read", "description": ""}
        for s in ("load", "notes", "kpis", "match")
    ]
    needs = {"kpis": ["notes", "load"]}
    made = [
        {"area": "retail-ops", "area_name": "Retail ops", "user": "Store lead",
         "key": "shelf-audit", "name": "Shelf audit", "tables": ["clean.visits"],
         "problem": "Which stores miss the agreed shelf share"},
        {"area": "commercial-finance", "area_name": "Commercial finance", "user": "",
         "key": "retailer-risk", "name": "Retailer risk", "tables": [],
         "problem": "Which retailers short-pay most often"},
        {"area": "empty-one", "area_name": "Empty one", "user": "",
         "key": "", "name": "", "tables": [], "problem": ""},
    ]  # fmt: skip
    areas = {a["id"]: a for a in studio.business_areas(blocks, needs, made)}
    # a new Business Area appears (even with no Subject Area yet); an existing one gains the subject
    assert set(areas) >= {"retail-ops", "empty-one", "commercial-finance"}
    assert areas["empty-one"]["subjects"] == []
    assert areas["retail-ops"]["approverRole"] == "Store lead"
    assert areas["commercial-finance"]["subjects"][-1]["id"] == "retailer-risk"
    audit = areas["retail-ops"]["subjects"][0]
    # every block is offered to drag on; the template is only load, its prerequisites and the KPI step
    assert [b["id"] for b in audit["blocks"]] == [b["id"] for b in blocks]
    assert audit["starter"] == ["sg-notes", "sg-load", "sg-kpis"]
    assert audit["custom"] and audit["goldTables"] == ["clean.visits"]


def test_a_created_subject_is_available_in_the_studio_with_its_source_tables(
    world: dict[str, Any],
) -> None:
    admin = world["admin"]
    made = ok(
        admin.post(
            "/api/insights/areas/commercial-finance/subjects",
            json={
                "name": "Retailer signals",
                "description": "",
                "problem": "Find the retailers whose deductions need attention",
                "tables": ["clean.deductions", "clean.retailers"],
            },
        ),
        201,
    )
    catalog = ok(admin.get("/api/studio/workspace"))["catalog"]
    area = next(a for a in catalog["areas"] if a["id"] == "commercial-finance")
    subject = next(s for s in area["subjects"] if s["id"] == made["key"])
    assert subject["custom"] is True
    assert subject["goldTables"] == ["clean.deductions", "clean.retailers"]
    assert subject["starter"]
    assert {b["id"] for b in subject["blocks"]} <= set(catalog["blockTypes"])
    edited = ok(
        admin.patch(
            f"/api/insights/areas/commercial-finance/subjects/{made['key']}",
            json={
                "name": "Retailer signals revised",
                "description": "Track uploaded deductions",
                "problem": "Find retailers whose promotion deductions need review",
                "tables": ["clean.deductions", "clean.retailers"],
            },
        )
    )
    assert edited["key"] == made["key"] and edited["name"] == "Retailer signals revised"
    refreshed = ok(admin.get("/api/studio/workspace"))["catalog"]
    area = next(a for a in refreshed["areas"] if a["id"] == "commercial-finance")
    updated = next(s for s in area["subjects"] if s["id"] == made["key"])
    assert updated["name"] == edited["name"]
    assert updated["description"] == "Track uploaded deductions"
    assert (
        admin.patch(
            "/api/insights/areas/commercial-finance/subjects/promotion-deductions",
            json={
                "name": "Changed builtin",
                "problem": "Should never change this builtin",
                "tables": [],
            },
        ).status_code
        == 409
    )

    graph = json.loads(json.dumps(catalog["graph"]))
    moved = next(n for n in graph["nodes"] if n["type"] == "sg-load")
    moved["x"] += 80
    graph["nodes"].append(
        {
            "id": "added-by-user",
            "type": "upload",
            "title": "Upload file",
            "x": 960,
            "y": 320,
            "config": {},
        }
    )
    spec = {
        "kind": "process-automation",
        "area": "commercial-finance",
        "values": {},
        "touched": [],
        "subjects": [made["key"]],
        "subjectsPicked": True,
        "title": "Editable subject canvas",
        "owner": "",
        "createdAt": 12345,
        "graph": graph,
        "subjectGraphs": {f"commercial-finance:{made['key']}": graph},
    }
    saved = ok(admin.put("/api/studio/spec", json={"spec": spec, "version": 0}))
    reopened = ok(admin.get(f"/api/studio/activity?useCase={saved['spec']['id']}"))[
        "spec"
    ]
    assert (
        next(n for n in reopened["graph"]["nodes"] if n["id"] == moved["id"])["x"]
        == moved["x"]
    )
    assert any(n["id"] == "added-by-user" for n in reopened["graph"]["nodes"])
    assert reopened["subjectGraphs"][f"commercial-finance:{made['key']}"] == graph
    ok(
        world["analyst"].post(f"/api/studio/test-run?useCase={saved['spec']['id']}"),
        202,
    )
    report_run = activity(admin)["report"]["source"]
    assert report_run is not None
    copied = ok(
        admin.get(f"/api/studio/reports/available?useCase={saved['spec']['id']}")
    )["reports"]
    # The canvas is a copy of ShelfGuard Report (it holds every step of it), so it shows what ShelfGuard
    # Report shows, Results and Validation, from its own run and named after the Subject Area
    ids_ = [r["id"] for r in copied]
    assert {"results", "validation"} <= set(ids_)
    assert not {
        "retailers",
        "queue",
        "ledger",
        "agreements",
        "compliance",
        "sales",
    } & set(ids_)
    assert all(r["title"].startswith("Retailer signals revised - ") for r in copied)
    one = ok(
        admin.get(
            f"/api/studio/reports/{copied[0]['id']}?useCase={saved['spec']['id']}"
        )
    )
    assert one["title"] == copied[0]["title"]
    own_kpis = ok(
        admin.get(
            f"/api/insights/kpis?useCase={saved['spec']['id']}&area=commercial-finance/{made['key']}"
        )
    )["kpis"]
    assert own_kpis
    assert all(k["areaKey"] == f"commercial-finance/{made['key']}" for k in own_kpis)
    assert all(k["proposedRunId"] == report_run["runId"] for k in own_kpis)


def test_upload_block_lists_csv_and_agreement_inputs_and_rejects_incomplete_data(
    world: dict[str, Any],
) -> None:
    admin = world["admin"]
    local_id = activity(admin)["dataset"]["id"]
    requirements = ok(admin.get("/api/studio/upload/requirements"))
    assert requirements["csv"] == [
        "retailers.csv",
        "stores.csv",
        "products.csv",
        "deductions.csv",
        "visits.csv",
        "sales_weekly.csv",
    ]
    assert requirements["metadata"] == "meta.json"
    assert requirements["documents"] == "agreements/*.md"
    assert world["analyst"].post("/api/studio/upload").status_code == 403
    upload_id = ok(admin.post("/api/studio/upload"), 201)["id"]
    assert (
        admin.put(
            f"/api/studio/upload/{upload_id}/file?path=_key/answer_key.json",
            content=b"{}",
        ).status_code
        == 400
    )
    ok(
        admin.put(
            f"/api/studio/upload/{upload_id}/file?path=meta.json",
            content=b'{"statement":3,"seed":5,"as_of_date":"2026-01-01","params":{"auto_file_limit_inr":200000}}',
        )
    )
    response = admin.post(f"/api/studio/upload/{upload_id}/finish")
    assert response.status_code == 400
    assert "Missing required files" in response.json()["detail"]
    from blocks.load_tables.block import table_specs

    for name, table in table_specs(None).items():
        header = ",".join(col.name for col in table.cols) + "\n"
        ok(
            admin.put(
                f"/api/studio/upload/{upload_id}/file?path={name}.csv",
                content=header.encode(),
            )
        )
    for number in range(1, 121):
        ok(
            admin.put(
                f"/api/studio/upload/{upload_id}/file?path=agreements/A{number:03}.md",
                content=f"# Promotion agreement A{number:03}\n".encode(),
            )
        )
    result = ok(admin.post(f"/api/studio/upload/{upload_id}/finish"))
    assert result["agreements"] == 120
    assert result["originals"] == 120 and result["amendments"] == 0
    assert result["dataset"]["name"] == f"import_{upload_id}"
    uploaded_id = result["dataset"]["id"]
    attached = ok(admin.get(f"/api/studio/upload/datasets/{uploaded_id}"))
    assert attached["dataset"]["id"] == uploaded_id and attached["originals"] == 120
    assert activity(admin)["dataset"]["id"] == local_id
    assert ok(admin.get("/api/insights/status"))["dataset"] != result["dataset"]["name"]

    graph = ok(admin.get("/api/studio/workspace"))["catalog"]["graph"]
    load = next(n for n in graph["nodes"] if n["type"] == "sg-load")
    trigger = next(n for n in graph["nodes"] if n["type"] == "trigger")
    upload = {
        "id": "uploaded-source",
        "type": "upload",
        "title": "Upload file",
        "x": load["x"] - 40,
        "y": load["y"],
        "config": {"datasetId": uploaded_id},
    }
    wired = {
        "nodes": [*graph["nodes"], upload],
        "edges": [
            *[
                e
                for e in graph["edges"]
                if not (e["from"] == trigger["id"] and e["to"] == load["id"])
            ],
            {"from": trigger["id"], "to": upload["id"]},
            {"from": upload["id"], "to": load["id"]},
        ],
    }
    assert canvas_flow.upload_dataset_id(graph) is None
    assert canvas_flow.upload_dataset_id(wired) == uploaded_id
    assert (
        canvas_flow.upload_dataset_id({**graph, "nodes": [*graph["nodes"], upload]})
        is None
    )
    with pytest.raises(ValueError, match="no uploaded dataset"):
        canvas_flow.upload_dataset_id(
            {
                **wired,
                "nodes": [
                    n if n["id"] != upload["id"] else {**upload, "config": {}}
                    for n in wired["nodes"]
                ],
            }
        )

    current = activity(admin)
    base_spec = current["spec"] or {
        "kind": "process-automation",
        "area": "commercial-finance",
        "values": {},
        "touched": [],
        "subjects": ["promotion-deductions"],
        "subjectsPicked": True,
        "title": "Uploaded source",
        "owner": "",
        "createdAt": 11,
    }
    waiting = {
        **wired,
        "nodes": [
            n if n["id"] != upload["id"] else {**upload, "config": {}}
            for n in wired["nodes"]
        ],
    }
    ok(
        admin.put(
            "/api/studio/spec",
            json={
                "spec": {**base_spec, "graph": waiting},
                "version": current["version"],
            },
        )
    )
    assert activity(admin)["dataset"] is None
    assert ok(admin.get("/api/studio/reports/available"))["reports"] == []
    current = activity(admin)
    spec = {**base_spec, "graph": wired}
    ok(
        admin.put(
            "/api/studio/spec", json={"spec": spec, "version": current["version"]}
        )
    )
    selected = activity(admin)
    assert selected["dataset"]["id"] == uploaded_id
    assert selected["report"]["source"] is None
    canvas_id = selected["spec"]["id"]
    assert (
        ok(admin.get(f"/api/insights/status?useCase={canvas_id}"))["dataset"]
        == result["dataset"]["name"]
    )
    assert ok(admin.get(f"/api/insights/semantic?useCase={canvas_id}"))["model"] is None
    assert ok(admin.get(f"/api/insights/kpis?useCase={canvas_id}"))["kpis"] == []
    assert (
        ok(admin.get(f"/api/studio/reports/available?useCase={canvas_id}"))["reports"]
        == []
    )
    ok(admin.post("/api/studio/test-run"), 202)
    assert activity(admin)["testRuns"][0]["datasetId"] == uploaded_id
    with world["app"].state.sessions.begin() as db:
        latest = db.scalars(select(Run).order_by(Run.id.desc())).first()
        assert latest is not None and latest.dataset_id == uploaded_id


def test_deleting_a_custom_subject_removes_its_saved_canvas_references(
    world: dict[str, Any],
) -> None:
    admin = world["admin"]
    made = ok(
        admin.post(
            "/api/insights/areas/commercial-finance/subjects",
            json={
                "name": "Temporary analysis",
                "description": "",
                "problem": "Find promotion deductions that need review",
                "tables": ["clean.deductions"],
            },
        ),
        201,
    )
    key = made["key"]
    graph = ok(admin.get("/api/studio/workspace"))["catalog"]["graph"]
    spec = {
        "kind": "process-automation",
        "area": "commercial-finance",
        "values": {},
        "touched": [],
        "subjects": [key],
        "subjectsPicked": True,
        "title": "Temporary canvas",
        "owner": "",
        "createdAt": 654321,
        "graph": graph,
        "subjectGraphs": {f"commercial-finance:{key}": graph},
    }
    saved = ok(admin.put("/api/studio/spec", json={"spec": spec, "version": 0}))["spec"]
    use_case_id = saved["id"]
    other_spec = {
        **spec,
        "subjects": ["promotion-deductions"],
        "title": "Keep this canvas",
        "createdAt": 654322,
        "subjectGraphs": {"commercial-finance:promotion-deductions": graph},
    }
    other = ok(admin.put("/api/studio/spec", json={"spec": other_spec, "version": 0}))[
        "spec"
    ]
    with world["app"].state.sessions.begin() as db:
        live_case = db.get(UseCase, use_case_id)
        assert live_case is not None
        live_case.live_enabled = True
        live_case.spec = {**live_case.spec, "stage": "live", "paused": False}
    assert (
        admin.delete(
            "/api/insights/areas/commercial-finance/subjects/promotion-deductions"
        ).status_code
        == 409
    )
    removed = ok(admin.delete(f"/api/insights/areas/commercial-finance/subjects/{key}"))
    assert use_case_id in removed["useCasesUpdated"]
    reopened = ok(admin.get(f"/api/studio/activity?useCase={use_case_id}"))["spec"]
    assert reopened["subjects"] == [] and reopened["graph"] is None
    assert reopened["stage"] == "draft"
    assert f"commercial-finance:{key}" not in reopened["subjectGraphs"]
    with world["app"].state.sessions.begin() as db:
        assert db.get(UseCase, use_case_id).live_enabled is False
    preserved = ok(admin.get(f"/api/studio/activity?useCase={other['id']}"))["spec"]
    assert preserved["subjects"] == ["promotion-deductions"]
    assert (
        preserved["subjectGraphs"]["commercial-finance:promotion-deductions"] == graph
    )
    area = next(
        a
        for a in ok(admin.get("/api/studio/workspace"))["catalog"]["areas"]
        if a["id"] == "commercial-finance"
    )
    assert key not in {s["id"] for s in area["subjects"]}


def ask(
    world: dict[str, Any],
    who: str = "admin",
    question: str = "Which KPIs are approved?",
) -> Any:
    body = {
        "question": question,
        "page": {
            "where": "kpis",
            "title": "ShelfGuard",
            "subject": "Dispute recovery",
            "snapshot": "Page: KPIs.",
        },
        "evidence": [
            {
                "title": "KPI availability",
                "kind": "kpi",
                "text": "2 approved, 1 suggested.",
            }
        ],
        "history": [{"q": "hello", "a": "Hi"}],
    }
    return world[who].post("/api/studio/assistant/ask", json=body)


def test_the_assistant_is_answered_by_the_model_from_the_page(
    world: dict[str, Any],
) -> None:
    reply = {
        "answer": "Two KPIs are approved.",
        "points": [],
        "follow_ups": [],
        "used": [1],
        "enough_context": True,
    }
    model = FakeModel([json.dumps(reply)])
    world["app"].state.make_model = lambda: model
    got = ok(
        ask(world, who="account_manager")
    )  # reading and explaining: every role may ask
    assert got["source"] == "model" and got["answer"] == "Two KPIs are approved."
    assert got["sources"] == [{"title": "KPI availability", "kind": "kpi", "asOf": ""}]
    assert "Page: KPIs." in model.seen[0][-1].content
    with world["app"].state.sessions() as db:
        entry = db.scalars(
            select(AuditEntry)
            .where(AuditEntry.action == "assistant.asked")
            .order_by(AuditEntry.id.desc())
        ).first()
    assert entry is not None and "Which KPIs" not in json.dumps(
        entry.detail
    )  # the question is not logged


def test_the_assistant_without_a_usable_model_says_why(world: dict[str, Any]) -> None:
    world["app"].state.make_model = lambda: None
    assert ok(ask(world)) == {"source": "none", "reason": "no model is configured"}

    def broken() -> Any:
        raise ModelError("no key")

    world["app"].state.make_model = broken
    assert ok(ask(world))["reason"] == "the model could not be reached"
    assert (
        world["admin"]
        .post("/api/studio/assistant/ask", json={"question": ""})
        .status_code
        == 422
    )


def test_the_assistant_is_throttled(world: dict[str, Any]) -> None:
    world["app"].state.make_model = lambda: None
    world["app"].state.assistant = security.Throttle(2, 300)
    assert ok(ask(world))["reason"] == "no model is configured"
    assert ok(ask(world))["reason"] == "no model is configured"
    assert ok(ask(world))["reason"] == "too many questions in a few minutes"


def test_a_subject_areas_report_comes_back_when_you_switch_back_to_it(
    world: dict[str, Any],
) -> None:
    """Switching to another Subject Area and back shows the first one's figures again,
    without a new run; the other Subject Area never shows them."""
    admin, analyst = world["admin"], world["analyst"]
    catalog = ok(admin.get("/api/studio/workspace"))["catalog"]
    spec = {
        "kind": "process-automation", "area": "commercial-finance", "values": {},
        "touched": [], "subjects": ["promotion-deductions"], "subjectsPicked": True,
        "title": "Switching", "owner": "", "graph": catalog["graph"], "createdAt": 12,
    }  # fmt: skip
    ok(admin.put("/api/studio/spec", json={"spec": spec, "version": 0}))
    ok(analyst.post("/api/studio/test-run"), 202)
    first = activity(admin)["report"]["source"]
    assert first is not None and first["current"] is True
    shown = ok(admin.get("/api/studio/reports/available"))["reports"]
    assert shown
    other = {
        **spec,
        "subjects": ["dispute-recovery"],
        "graph": _starter_flow(catalog, "commercial-finance", "dispute-recovery"),
    }
    version = activity(admin)["version"]
    ok(admin.put("/api/studio/spec", json={"spec": other, "version": version}))
    assert activity(admin)["report"]["source"] is None
    assert ok(admin.get("/api/studio/reports/available"))["reports"] == []
    version = activity(admin)["version"]
    ok(admin.put("/api/studio/spec", json={"spec": spec, "version": version}))
    back = activity(admin)["report"]["source"]
    assert back is not None and back["runId"] == first["runId"]
    assert ok(admin.get("/api/studio/reports/available"))["reports"] == shown


def test_promotion_pass_through_shows_where_the_money_went(
    world: dict[str, Any],
) -> None:
    """Its own Subject Area of Commercial finance: the starter flow measures compliance first (the
    gap is split by what a dispute can claim), and the report's parts add up to the fees."""
    admin, analyst = world["admin"], world["analyst"]
    catalog = ok(admin.get("/api/studio/workspace"))["catalog"]
    area = next(a for a in catalog["areas"] if a["id"] == "commercial-finance")
    subject = next(s for s in area["subjects"] if s["id"] == "promotion-pass-through")
    assert [b["id"] for b in subject["blocks"]] == ["sg-passthrough"]
    assert "sg-kpis" in {b["id"] for b in subject["needs"]}
    graph = _starter_flow(catalog, "commercial-finance", "promotion-pass-through")
    card = next(n for n in catalog["graph"]["nodes"] if n["id"] == "recommend")
    source = next(n["id"] for n in graph["nodes"] if n["type"] == "sg-passthrough")
    graph = {
        "nodes": [*graph["nodes"], card],
        "edges": [*graph["edges"],
                  {"id": "adv", "from": source, "to": "recommend", "port": "out"}],
    }  # fmt: skip
    spec = {
        **_finance_spec(graph, 9_000_027), "subjects": ["promotion-pass-through"],
        "title": "Promotion pass-through",
    }  # fmt: skip
    ok(admin.put("/api/studio/spec", json={"spec": spec, "version": 0}))
    ident = activity(admin)["spec"]["id"]
    ok(analyst.post(f"/api/studio/test-run?useCase={ident}"), 202)
    run = activity(admin)["testRuns"][0]
    assert run["state"] == "ok", (run["errors"], run["ended"])
    plan = run["plan"]
    assert plan.index("kpis") < plan.index("passthrough")
    assert "rules" not in plan  # no finding is made or changed on the way

    report = ok(admin.get(f"/api/studio/reports/passthrough?useCase={ident}"))
    stats = {s["label"]: s["value"] for s in report["stats"]}
    parts = report["split"]["parts"]
    assert sum(p["value"] for p in parts) == pytest.approx(stats["Paid for price cuts"])
    assert sum(p["value"] for p in parts[1:]) == pytest.approx(stats["Not passed on"])
    tables = {s["id"]: s["rows"] for s in report["sections"]}
    assert sum(r["gap"] for r in tables["retailers"]) == pytest.approx(
        stats["Not passed on"]
    )
    assert all(r["discount"] >= 0 and r["why"] for r in tables["agreements"])
    key = tables["agreements"][0]["agreement"]
    detail = ok(
        admin.get(f"/api/studio/reports/passthrough/detail?key={key}&useCase={ident}")
    )
    assert detail["rows"] and "A" in detail["title"]
    (advice,) = ok(admin.get(f"/api/insights/recommendations?useCase={ident}"))["areas"]
    assert "reached shoppers" in advice["reading"]
    cited = {f["table"] for i in advice["items"] for f in i["evidence"]}
    assert "kpi.promo_pass_through" in cited


def test_promotion_reorder_is_its_own_subject_area_with_its_own_flow_and_report(
    world: dict[str, Any],
) -> None:
    """A Subject Area of Key account management, apart from Promotion ROI: its flow runs the
    ROI step first (the reorder reads its extend rows), then the reorder step; its report
    lists a quantity per promotion proposed for extension."""
    admin, analyst = world["admin"], world["analyst"]
    catalog = ok(admin.get("/api/studio/workspace"))["catalog"]
    area = next(a for a in catalog["areas"] if a["id"] == "key-account-management")
    subject = next(s for s in area["subjects"] if s["id"] == "promotion-reorder")
    assert [b["id"] for b in subject["blocks"]] == ["sg-reorder"]
    assert "sg-roi" in {b["id"] for b in subject["needs"]}
    assert [r["id"] for r in subject["reports"]] == ["reorder"]
    spec = {
        "kind": "process-automation", "area": "key-account-management", "values": {},
        "touched": [], "subjects": ["promotion-reorder"], "subjectsPicked": True,
        "title": "Promotion reorder", "owner": "",
        "graph": _starter_flow(catalog, "key-account-management", "promotion-reorder"),
        "createdAt": 9_000_022,
    }  # fmt: skip
    ok(admin.put("/api/studio/spec", json={"spec": spec, "version": 0}))
    ok(analyst.post("/api/studio/test-run"), 202)
    run = activity(admin)["testRuns"][0]
    assert run["state"] == "ok", (run["errors"], run["ended"])
    plan = run["plan"]
    assert plan.index("roi") < plan.index("reorder")
    assert "rules" not in plan  # no finding is made or changed on the way

    report = ok(admin.get("/api/studio/reports/reorder"))
    assert report["title"] == "Promotion reorder"
    stats = {s["label"]: s["value"] for s in report["stats"]}
    assert "Units, promotions added up" in stats
    if report["sections"]:
        rows = report["sections"][0]["rows"]
        assert stats["Promotions to reorder for"] == len(rows)
        assert all(r["units"] > 0 and r["why"] for r in rows)
        detail = ok(
            admin.get(f"/api/studio/reports/reorder/detail?key={rows[0]['agreement']}")
        )
        assert detail["rows"] and detail["rows"][0]["units"] > 0
    available = ok(admin.get("/api/studio/reports/available"))["reports"]
    assert "reorder" in {r["id"] for r in available}


def test_a_copy_of_a_subject_area_shows_exactly_that_subject_areas_reports(
    world: dict[str, Any],
) -> None:
    """Copying a subject area records where it came from: the copy lists, and a run fills, the same
    reports as the original, each named after the copy."""
    admin, analyst = world["admin"], world["analyst"]
    made = ok(
        admin.post(
            "/api/insights/areas/commercial-finance/subjects",
            json={
                "name": "Recovery copy",
                "description": "",
                "problem": "Follow the disputes the same way as the original",
                "tables": ["clean.deductions", "clean.retailers"],
                "copy_from": "commercial-finance:dispute-recovery",
            },
        ),
        201,
    )
    catalog = ok(admin.get("/api/studio/workspace"))["catalog"]
    area = next(a for a in catalog["areas"] if a["id"] == "commercial-finance")
    original = next(s for s in area["subjects"] if s["id"] == "dispute-recovery")
    copy = next(s for s in area["subjects"] if s["id"] == made["key"])
    assert [r["id"] for r in copy["reports"]] == [r["id"] for r in original["reports"]]
    assert copy["custom"] is True
    graph = _starter_flow(catalog, "commercial-finance", "dispute-recovery")
    spec = {
        "kind": "process-automation", "area": "commercial-finance", "values": {},
        "touched": [], "subjects": [made["key"]], "subjectsPicked": True,
        "title": "Recovery copy", "owner": "", "graph": graph,
        "createdAt": 9_000_023,
    }  # fmt: skip
    ok(admin.put("/api/studio/spec", json={"spec": spec, "version": 0}))
    ok(analyst.post("/api/studio/test-run"), 202)
    shown = ok(admin.get("/api/studio/reports/available"))["reports"]
    assert {r["id"] for r in shown} <= {r["id"] for r in original["reports"]}
    assert shown and all(r["title"].startswith("Recovery copy - ") for r in shown)


def _finance_spec(graph: dict[str, Any], created: int) -> dict[str, Any]:
    return {
        "kind": "process-automation", "area": "commercial-finance", "values": {},
        "touched": [], "subjects": ["promotion-deductions"], "subjectsPicked": True,
        "title": "ShelfGuard", "owner": "", "graph": graph, "createdAt": created,
    }  # fmt: skip


def test_the_recommendations_card_joins_an_old_canvas_once(
    world: dict[str, Any],
) -> None:
    """A canvas saved before the AI recommendations existed gets the card, connected; once the
    person has had it, taking it off keeps it off. A canvas with no insight cards gets none."""
    config = world["app"].state.config
    graph = ok(world["admin"].get("/api/studio/workspace"))["catalog"]["graph"]
    old = {
        "nodes": [n for n in graph["nodes"] if n["id"] != "recommend"],
        "edges": [e for e in graph["edges"] if e["to"] != "recommend"],
    }
    spec = {"graph": old, "insightsOffered": True}
    got = studio.canvas_of(config, spec)
    assert got is not None
    assert [n["type"] for n in got["nodes"]].count("sg-recommend") == 1
    into = {e["from"] for e in got["edges"] if e["to"] == "recommend"}
    assert "approved" in into and len(into) > 1
    assert studio.graph_problems(config, got) == []
    assert studio.canvas_of(config, {**spec, "graph": got}) == got
    after = studio.canvas_of(config, {**spec, "recommendationsOffered": True})
    assert after is not None
    assert "sg-recommend" not in {n["type"] for n in after["nodes"]}
    bare = {
        "nodes": [n for n in old["nodes"] if n["id"] != "approved"],
        "edges": [e for e in old["edges"] if "approved" not in (e["from"], e["to"])],
    }
    plain = studio.canvas_of(config, {**spec, "graph": bare})
    assert plain is not None
    assert "sg-recommend" not in {n["type"] for n in plain["nodes"]}


def test_a_report_gets_its_recommendations(world: dict[str, Any]) -> None:
    """A run keeps one set per Subject Area: data ones with their figures, general ones without.
    Asking again is a dry run of the flow up to that step, for an admin or analyst only."""
    admin, analyst = world["admin"], world["analyst"]
    graph = ok(admin.get("/api/studio/workspace"))["catalog"]["graph"]
    ok(
        admin.put(
            "/api/studio/spec", json={"spec": _finance_spec(graph, 71), "version": 0}
        )
    )
    ok(analyst.post("/api/studio/test-run"), 202)
    run = activity(admin)["testRuns"][0]
    assert run["state"] == "ok", run["errors"]
    assert run["plan"][-1] == "recommend"
    ident = activity(admin)["spec"]["id"]
    url = f"/api/insights/recommendations?useCase={ident}"
    areas = {a["areaKey"]: a for a in ok(admin.get(url))["areas"]}
    mine = areas["commercial-finance/promotion-deductions"]
    assert mine["source"] == "rules" and mine["runId"]
    kinds = {i["kind"] for i in mine["items"]}
    assert kinds == {"data", "general"}
    for item in mine["items"]:
        assert bool(item["evidence"]) == (item["kind"] == "data")

    manager = world["account_manager"]
    assert ok(manager.get(url))["areas"]
    assert manager.post(url).status_code == 403
    asked = ok(analyst.post(url), 202)["runId"]
    with world["app"].state.sessions() as db:
        again = db.get(Run, asked)
        assert (again.until_step, again.mode) == ("recommend", "step")
        assert again.status == "ok"
    assert len(ok(admin.get(url))["areas"]) == len(areas)


def test_asking_for_recommendations_needs_the_card(world: dict[str, Any]) -> None:
    admin = world["admin"]
    graph = ok(admin.get("/api/studio/workspace"))["catalog"]["graph"]
    drawn = {
        "nodes": [n for n in graph["nodes"] if n["id"] != "recommend"],
        "edges": [e for e in graph["edges"] if e["to"] != "recommend"],
    }
    ok(
        admin.put(
            "/api/studio/spec", json={"spec": _finance_spec(drawn, 72), "version": 0}
        )
    )
    ident = activity(admin)["spec"]["id"]
    reply = admin.post(f"/api/insights/recommendations?useCase={ident}")
    assert reply.status_code == 409 and "not on this canvas" in reply.text


def test_recommendations_show_only_with_the_card_and_its_run(
    world: dict[str, Any],
) -> None:
    """Take the card off and the report has none, before and after the next run, though older advice
    is still kept; put it back and it waits for a run. Another use case never shows them."""
    admin = world["admin"]
    full = ok(admin.get("/api/studio/workspace"))["catalog"]["graph"]
    bare = {
        "nodes": [n for n in full["nodes"] if n["id"] != "recommend"],
        "edges": [e for e in full["edges"] if e["to"] != "recommend"],
    }
    loose = {
        "nodes": full["nodes"],
        "edges": [e for e in full["edges"] if e["to"] != "recommend"],
    }

    def save(graph: dict[str, Any], created: int, ident: int | None = None) -> int:
        spec = _finance_spec(graph, created)
        if ident is None:
            body = {"spec": spec, "version": 0}
        else:
            now = ok(admin.get(f"/api/studio/activity?useCase={ident}"))
            body = {"spec": {**spec, "id": ident}, "version": now["version"]}
        reply = ok(admin.put("/api/studio/spec", json=body))
        return int(reply["spec"]["id"])

    def shown(ident: int) -> list[dict[str, Any]]:
        url = f"/api/insights/recommendations?useCase={ident}"
        return list(ok(admin.get(url))["areas"])

    def test_run(ident: int) -> None:
        ok(admin.post(f"/api/studio/test-run?useCase={ident}"), 202)

    mine = save(full, 73)
    other = save(full, 74)
    test_run(mine)
    # Only the canvas's own Subject Area is written for
    assert [a["areaKey"] for a in shown(mine)] == [
        "commercial-finance/promotion-deductions"
    ]
    assert shown(other) == []

    save(loose, 73, mine)
    assert shown(mine) == []  # drawn, but nothing leads to it
    save(bare, 73, mine)
    assert shown(mine) == []
    test_run(mine)
    assert shown(mine) == []

    moved = {
        "nodes": [
            {**n, "id": "advice"} if n["id"] == "recommend" else n
            for n in full["nodes"]
        ],
        "edges": [
            {**e, "to": "advice"} if e["to"] == "recommend" else e
            for e in full["edges"]
        ],
    }
    save(moved, 73, mine)
    assert shown(mine) == []  # back on the canvas, not run yet
    test_run(mine)
    assert len(shown(mine)) == 1


def test_recommendations_read_the_report_and_the_steps_drawn_into_the_card(
    world: dict[str, Any],
) -> None:
    """The advice reads its Subject Area's own tables, and those of the steps drawn into the card.
    Asking again also runs a step that makes the area's figures but is not drawn into the card."""
    admin, config = world["admin"], world["app"].state.config
    full = ok(admin.get("/api/studio/workspace"))["catalog"]["graph"]

    def wired(*sources: str) -> dict[str, Any]:
        edges = [e for e in full["edges"] if e["to"] != "recommend"]
        edges += [
            {"id": f"w-{s}", "from": s, "to": "recommend", "port": "out"}
            for s in sources
        ]
        return {"nodes": full["nodes"], "edges": edges}

    roi = {"kpi.promo_roi"}
    alone = lineage.feed(config, wired("approved"), "recommend", roi)
    into = {e["from"] for e in alone["edges"] if e["to"] == "recommend"}
    assert into == {"approved", "roi"}
    joined = wired("approved", "roi")
    assert lineage.feed(config, joined, "recommend", roi) == joined

    def tables(graph: dict[str, Any], created: int) -> set[str]:
        spec = _finance_spec(graph, created)
        ok(admin.put("/api/studio/spec", json={"spec": spec, "version": 0}))
        ident = activity(admin)["spec"]["id"]
        ok(admin.post(f"/api/studio/test-run?useCase={ident}"), 202)
        areas = ok(admin.get(f"/api/insights/recommendations?useCase={ident}"))["areas"]
        assert areas[0]["reading"]
        data = [i for i in areas[0]["items"] if i["kind"] == "data"]
        assert data and all(i["impact"] and i["goal"] for i in data)
        return {f["table"] for i in data for f in i["evidence"]}

    assert "kpi.promo_roi" not in tables(wired("approved"), 75)
    assert "kpi.promo_roi" in tables(joined, 76)


def _broken_copy(world: dict[str, Any], name: str) -> Path:
    """A copy of the dataset with one deduction broken in each way the checks look for."""
    data = world["app"].state.config.data_root
    folder: Path = data / name
    shutil.copytree(data / "out", folder, ignore=shutil.ignore_patterns("_key"))
    with (folder / "deductions.csv").open(encoding="utf-8", newline="") as handle:
        rows = list(csv.reader(handle))
    at = {column: i for i, column in enumerate(rows[0])}
    rows[1][at["amount"]] = ""
    rows[2][at["amount"]] = "-50"
    rows[3][at["retailer_id"]] = "R99"
    rows[4][at["date"]] = "2031-01-01"
    rows.append(list(rows[5]))
    with (folder / "deductions.csv").open("w", encoding="utf-8", newline="") as handle:
        csv.writer(handle).writerows(rows)
    return folder


def test_a_dataset_is_checked_before_it_is_used(world: dict[str, Any]) -> None:
    admin, analyst = world["admin"], world["analyst"]

    def setup() -> dict[str, dict[str, Any]]:
        return {
            d["name"]: d for d in ok(admin.get("/api/studio/configure"))["datasets"]
        }

    good = setup()["out"]
    url = f"/api/studio/datasets/{good['id']}/quality"
    assert world["account_manager"].post(url).status_code == 403
    found = ok(analyst.post(url))
    assert found["verdict"]["status"] == "fit"
    assert found["passed"] == len(found["checks"]) == 11
    assert [f["ok"] for f in found["files"]] == [True] * 8
    assert found["deductions"] == {"total": 600, "usable": 600}
    assert setup()["out"]["quality"] == found  # kept for the next visit
    assert admin.post("/api/studio/datasets/999999/quality").status_code == 404

    folder = _broken_copy(world, "broken")
    before = {p.name: p.read_bytes() for p in folder.glob("*.*")}
    try:
        ok(admin.get("/api/datasets"))  # registers the folder
        broken = setup()["broken"]
        assert broken["quality"] is None
        got = ok(admin.post(f"/api/studio/datasets/{broken['id']}/quality"))
        states = {c["id"]: c["state"] for c in got["checks"]}
        for check in (
            "completeness",
            "validity",
            "uniqueness",
            "consistency",
            "timeliness",
        ):
            assert states[check] == "warn", check
        assert states["required"] == states["format"] == states["documents"] == "pass"
        assert got["verdict"]["status"] == "review"
        assert got["deductions"] == {"total": 601, "usable": 596}
        assert "do not reach the analyst queue" in got["verdict"]["text"]
        assert {p.name: p.read_bytes() for p in folder.glob("*.*")} == before
        assert "_key" not in json.dumps(got)

        # New files under the same name: the old verdict no longer stands
        meta = json.loads((folder / "meta.json").read_text("utf-8"))
        (folder / "meta.json").write_text(json.dumps({**meta, "seed": 4343}), "utf-8")
        ok(admin.get("/api/datasets"))
        assert setup()["broken"]["quality"] is None
    finally:
        shutil.rmtree(folder)
        ok(admin.get("/api/datasets"))


def test_a_dataset_no_run_could_use_is_not_fit(tmp_path: Path) -> None:
    """Missing files stop the checks; rows that all break one rule are a blocker, with the reason."""
    found = quality.examine(tmp_path)
    assert found["verdict"]["status"] == "not_fit"
    states = {c["id"]: c["state"] for c in found["checks"]}
    assert states["required"] == "fail"
    assert states["completeness"] == states["documents"] == "skipped"
    assert not any(f["ok"] for f in found["files"])
    assert "Add the missing ones" in found["verdict"]["text"]

    folder = tmp_path / "d"
    subprocess.run(
        [sys.executable, "data/generate.py", "--seed", "5", "--out", str(folder)],
        cwd=ROOT, check=True, capture_output=True,
    )  # fmt: skip
    with (folder / "deductions.csv").open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    for row in rows:
        row["deduction_id"] = "DED-" + row["deduction_id"][1:]
    with (folder / "deductions.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    found = quality.examine(folder)
    assert found["verdict"]["status"] == "not_fit"
    assert found["deductions"]["usable"] == 0
    validity = next(c for c in found["checks"] if c["id"] == "validity")
    assert validity["state"] == "fail"
    assert validity["examples"][0]["column"] == "deduction_id"


def _small_dataset(tmp_path: Path) -> Path:
    folder = tmp_path / "d"
    subprocess.run(
        [sys.executable, "data/generate.py", "--seed", "5", "--out", str(folder)],
        cwd=ROOT, check=True, capture_output=True,
    )  # fmt: skip
    return folder


def test_the_files_themselves_are_checked(tmp_path: Path) -> None:
    """Wrong names, copies, gaps in the numbering and broken rows, each under its own check."""
    folder = _small_dataset(tmp_path)

    def checks() -> dict[str, dict[str, Any]]:
        return {c["id"]: c for c in quality.examine(folder)["checks"]}

    assert {c["state"] for c in checks().values()} == {"pass"}

    shutil.copy(folder / "stores.csv", folder / "Stores (1).csv")
    (folder / "agreements" / "agreement-7.md").write_text("draft", "utf-8")
    (folder / "price_notes.csv").write_text("a\n1\n", "utf-8")  # an extra: allowed
    found = checks()
    assert found["names"]["state"] == found["duplicates"]["state"] == "warn"
    assert {e["table"] for e in found["names"]["examples"]} == {
        "Stores (1).csv",
        "agreements/agreement-7.md",
    }
    assert found["duplicates"]["detail"] == "Stores (1).csv: the same as stores.csv"
    (folder / "Stores (1).csv").unlink()
    (folder / "agreements" / "agreement-7.md").unlink()

    with (folder / "visits.csv").open("a", encoding="utf-8") as handle:
        handle.write("V99999,S0001\n")
    found = checks()
    assert found["format"]["state"] == "fail"
    assert found["format"]["examples"][0]["table"] == "visits.csv"
    assert found["completeness"]["state"] == "skipped"

    for path in (folder / "agreements").glob("A004*.md"):
        path.unlink()
    found = checks()
    assert found["names"]["state"] == "fail"
    assert "no gaps" in found["names"]["examples"][0]["problem"]
    if len(list((folder / "agreements").glob("A???.md"))) < 120:
        assert found["required"]["state"] == "fail"


def _finished(store: Store, limit: float | None = 200000.0) -> dict[str, Any]:
    tables = []
    for name in store.tables():
        layer, _, table = name.partition(".")
        columns = [
            {"name": c["column_name"]} for c in store.query(f"DESCRIBE {name}")
        ]  # fmt: skip
        rows = store.query(f"SELECT count(*) AS n FROM {name}")[0]["n"]
        tables.append(
            {"layer": layer, "table": table, "rows": rows, "columns": columns}
        )
    return quality.finished(store.query, tables, limit)


def test_the_tables_a_run_built_are_checked_before_a_report(tmp_path: Path) -> None:
    """Each check on the finished tables passes on good ones and names what is wrong on bad ones."""

    def raw(rows: str) -> Store:
        (tmp_path / "deductions.csv").write_text(f"deduction_id,amount\n{rows}", "utf-8")  # fmt: skip
        made = Store()
        made.load_dir(tmp_path)
        return made

    deduction = {"deduction_id": "D1", "retailer_id": "R1", "amount": 300000.0}
    store = raw("D1,300000\n")
    store.write("clean.deductions", [deduction])
    store.write("clean.stores", [{"store_id": "S1"}])
    month = {"agreement_id": "A001", "compliance_rate": 0.5, "stores_complying": 1, "stores_visited": 2}  # fmt: skip
    store.write("kpi.agreement_month_compliance", [month])
    store.write("kpi.store_month_compliance", [{"store_id": "S1"}])
    filed = {"deduction_id": "D1", "finding": "invalid", "amount": 1000.0, "route": "auto_filed"}  # fmt: skip
    store.write("kpi.dispute_ledger", [filed])
    good = _finished(store)
    assert good["passed"] == len(good["checks"]) == 5

    store = raw("D1,300000\nD2,10\n")
    store.write("clean.deductions", [deduction])
    store.write("clean.stores", [{"store_id": "S1"}])
    store.write("kpi.agreement_month_compliance", [{**month, "compliance_rate": 1.5}])
    store.write("kpi.store_month_compliance", [{"store_id": "S9"}])
    store.write("kpi.dispute_ledger", [{**filed, "amount": 250000.0}])
    bad = {c["id"]: c for c in _finished(store)["checks"]}
    assert bad["carried"]["state"] == "warn"
    assert "1 row of 2 left out" in bad["carried"]["detail"]
    for ident, said in (
        ("linked", "clean.stores"),
        ("ranges", "outside 0 to 1"),
        ("ledger", "over the limit"),
    ):
        assert bad[ident]["state"] == "fail", ident
        assert said in bad[ident]["detail"]

    # Nothing built yet: said, and not called a failure
    assert {c["state"] for c in _finished(Store())["checks"]} == {"skipped"}


def test_each_report_names_the_tables_behind_it(world: dict[str, Any]) -> None:
    """The picture of one report holds its own tables and what those are built from, and nothing loose."""
    admin = world["admin"]
    reports = {
        r["id"]: r for r in ok(admin.get("/api/insights/report-sources"))["reports"]
    }
    roi = reports["commercial-finance/promotion-roi/roi"]
    ledger = reports["commercial-finance/dispute-recovery/ledger"]
    assert "kpi.promo_roi" in roi["direct"]
    assert "kpi.dispute_ledger" in ledger["direct"]
    assert not any("promo_roi" in link["to"] for link in ledger["links"])
    for r in reports.values():
        ends = {link["to"] for link in r["links"]}
        starts = {link["from"] for link in r["links"]}
        # Every table in the picture leads to the report, and every path starts at a raw table or the agreements
        assert ends <= starts | set(r["direct"]), r["id"]
        assert all(t in ends for t in starts | set(r["direct"]) if not t.startswith("raw.")), r["id"]  # fmt: skip
    # With no warehouse the screen is told so, instead of getting an error
    assert ok(admin.get("/api/insights/warehouse/quality"))["connected"] is False
