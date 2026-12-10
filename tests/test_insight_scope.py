"""The semantic layer and the KPI proposals serve the canvas's Business Area and Subject Area, not every area."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from service import insights
from service.models import Base, User


@pytest.fixture
def db() -> Iterator[Session]:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        insights.seed_areas(session)
        session.flush()
        yield session


def names(found: list[dict[str, object]]) -> list[str]:
    return [str(a["subject_area"]) for a in found]


def test_a_canvas_serves_only_its_own_subject_area(db: Session) -> None:
    scope = insights.canvas_scope(
        {"area": "key-account-management", "subjects": ["store-execution"]}
    )
    assert names(insights.area_scopes(db, scope)) == ["Store execution"]


def test_the_recovery_forecast_canvas_serves_only_the_recovery_forecast(
    db: Session,
) -> None:
    scope = insights.canvas_scope(
        {"area": "commercial-finance", "subjects": ["recovery-forecast"]}
    )
    found = insights.area_scopes(db, scope)
    assert names(found) == ["Recovery forecast"]
    assert "kpi.recovery_forecast" in found[0]["tables"]


def test_no_scope_serves_every_area(db: Session) -> None:
    assert len(insights.area_scopes(db, None)) == 6
    assert insights.canvas_scope({}) is None


def test_a_subject_area_a_person_added_is_served_with_its_business_area(
    db: Session,
) -> None:
    user = User(email="a@test.local", name="A", role="admin", password_hash="x")
    db.add(user)
    db.flush()
    insights.create_subject_area(
        db, user, "commercial-finance", "Retailer risk",
        "", "Which retailers short-pay most often", [], None,
    )  # fmt: skip
    scope = insights.canvas_scope(
        {"area": "commercial-finance", "subjects": ["promotion-deductions"]}
    )
    assert names(insights.area_scopes(db, scope)) == [
        "Promotion deductions",
        "Retailer risk",
    ]


def test_an_unknown_scope_falls_back_to_every_area(db: Session) -> None:
    scope = insights.canvas_scope({"area": "nothing-here", "subjects": ["x"]})
    assert len(insights.area_scopes(db, scope)) == 6


def test_the_run_is_told_only_the_canvas_areas(db: Session) -> None:
    from service.models import Dataset

    dataset = Dataset(name="out", as_of_date="2026-01-01", seed=1)
    db.add(dataset)
    db.flush()
    scope = insights.canvas_scope(
        {"area": "key-account-management", "subjects": ["promotion-agreements"]}
    )
    settings = insights.run_settings(db, dataset, scope=scope)
    assert len(settings["semantic"]["areas"]) == 1
    assert settings["semantic"]["areas"] == settings["proposals"]["areas"]
    assert "Promotion agreements" in settings["proposals"]["areas"][0]


def test_only_the_canvas_areas_approved_kpis_are_computed(db: Session) -> None:
    from service.models import Dataset, KpiProposalRow

    dataset = Dataset(name="out2", as_of_date="2026-01-01", seed=1)
    db.add(dataset)
    db.flush()
    for key, area in (
        ("a", "commercial-finance/promotion-deductions"),
        ("b", "key-account-management/store-execution"),
    ):
        db.add(
            KpiProposalRow(
                dataset_id=dataset.id, kpi_id=key, name=key, sql="SELECT 1 AS value",
                area_key=area, status="approved",
            )
        )  # fmt: skip
    db.flush()
    scope = insights.canvas_scope(
        {"area": "key-account-management", "subjects": ["store-execution"]}
    )
    approved = insights.run_settings(db, dataset, scope=scope)["approved"]["approved"]
    assert len(approved) == 1 and '"id": "b"' in approved[0]
    assert len(insights.run_settings(db, dataset)["approved"]["approved"]) == 2
