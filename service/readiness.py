"""The lifecycle (draft, tested, sandbox, live) and the checks before going live."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from service import catalog
from service.models import AppConfig, Run


def app_config(db: Session) -> AppConfig:
    row = db.get(AppConfig, 1)
    if row is None:
        row = AppConfig(
            id=1,
            name="ShelfGuard: dispute unearned promotion deductions",
            owner="",
            setup_done=False,
            live_enabled=False,
        )
        db.add(row)
        db.flush()
    return row


def _last_test(
    db: Session,
    config: AppConfig,
    current: dict[str, Any],
    use_case_id: int | None = None,
    dataset_id: int | None = None,
) -> Run | None:
    """The latest good test run on the active data with today's settings."""
    runs = db.scalars(
        select(Run)
        .where(
            Run.mode == "test",
            Run.status == "ok",
            Run.dataset_id
            == (dataset_id if dataset_id is not None else config.active_dataset_id),
            *([Run.use_case_id == use_case_id] if use_case_id else []),
        )
        .order_by(Run.id.desc())
        .limit(1)
    )
    run = runs.first()
    return run if run is not None and run.settings_used == current else None


def readiness(db: Session) -> dict[str, Any]:
    config = app_config(db)
    current = catalog.overrides(db)
    test = _last_test(db, config, current)
    other = any(
        run.settings_used == current
        for run in db.scalars(
            select(Run).where(
                Run.mode == "test",
                Run.status == "ok",
                Run.dataset_id != config.active_dataset_id,
            )
        )
    )
    summary = test.summary if test else {}
    checks = [
        ("setup", "Use case is set up", config.setup_done, "Finish the setup screen."),
        ("owner", "An owner is named", bool(config.owner.strip()), "Name an owner."),
        (
            "tested",
            "Test run passes on the active data with the current settings",
            test is not None,
            "Start a test run.",
        ),
        (
            "sandbox",
            "Test run passes on a second dataset",
            other,
            "Test another dataset (add one under Manage).",
        ),
        (
            "no_valid_filed",
            "No valid deduction would be filed",
            test is not None and summary.get("valid_auto_filed") == 0,
            "A test run must show zero.",
        ),
        (
            "citations",
            "Every automatic filing cites its agreements",
            test is not None and summary.get("auto_filed_without_citation") == 0,
            "A test run must show none without a citation.",
        ),
    ]
    items = [
        {"id": i, "label": label, "ok": bool(ok), "fix": "" if ok else fix}
        for i, label, ok, fix in checks
    ]
    ready = all(item["ok"] for item in items)
    if config.live_enabled:
        stage = "live"
    elif test is not None and other:
        stage = "sandbox"
    elif test is not None:
        stage = "tested"
    else:
        stage = "draft"
    return {"stage": stage, "ready": ready, "checks": items}
