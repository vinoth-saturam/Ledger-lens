"""The semantic layer and the KPI proposals serve the canvas's Business Area and Subject Area, not every area."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from service import insights
from service.models import Base, BusinessArea, SubjectArea, User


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
    assert len(insights.area_scopes(db, None)) == 10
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
    assert len(insights.area_scopes(db, scope)) == 10


def test_the_statements_own_subject_area_is_never_a_kpi_scope(db: Session) -> None:
    """ShelfGuard Report is the statement's use case, not a business view: no KPI is suggested for it,
    so a canvas that names only it is served every business area, as an unknown scope is."""
    assert "ShelfGuard Report" not in names(insights.area_scopes(db, None))
    only = insights.canvas_scope(
        {"area": "commercial-finance", "subjects": [insights.STATEMENT_SUBJECT]}
    )
    served = insights.area_scopes(db, only)
    assert len(served) == 10 and "ShelfGuard Report" not in names(served)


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


def test_a_built_in_subject_area_that_moved_leaves_its_old_business_area(
    db: Session,
) -> None:
    """A database seeded before Promotion ROI moved to Commercial finance has it under Key account
    management too: seeding again removes that row, and never touches what a person made."""
    old = db.scalar(
        select(BusinessArea).where(BusinessArea.key == "key-account-management")
    )
    assert old is not None
    db.add_all(
        [
            SubjectArea(
                business_area_id=old.id, key="promotion-roi", name="Promotion ROI",
                problem="", tables=[], builtin=True,
            ),
            SubjectArea(
                business_area_id=old.id, key="my-own", name="Mine",
                problem="Something a person made", tables=[], builtin=False,
            ),
        ]
    )  # fmt: skip
    db.flush()
    insights.seed_areas(db)
    db.flush()

    def where(key: str) -> list[str]:
        rows = db.execute(
            select(BusinessArea.key)
            .join(SubjectArea, SubjectArea.business_area_id == BusinessArea.id)
            .where(SubjectArea.key == key)
        )
        return [r[0] for r in rows]

    assert where("promotion-roi") == ["commercial-finance"]
    assert where("my-own") == ["key-account-management"]
