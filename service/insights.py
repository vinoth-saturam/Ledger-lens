"""Business areas, subject areas, the semantic layer and the KPI suggestions, in the app database.

What the blocks produce (the semantic layer, the proposed KPIs, the values of the approved
ones) is saved here after every run that built it, and what the people decide (a new area, a
KPI approved or turned down) is handed back to the blocks as settings for the next run. A KPI
is computed only from the run after its approval. Nothing in here touches a finding, an
amount or a filing.
"""

from __future__ import annotations

import json
import re
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from service import audit, catalog, studio_state
from service.config import ROOT
from service.models import (
    BusinessArea,
    Dataset,
    KpiProposalRow,
    RecommendationRow,
    Run,
    SemanticModelRow,
    SubjectArea,
    UseCase,
    User,
    utcnow,
)

INSIGHT_IDS = catalog.INSIGHT_IDS
ONTOLOGY = ROOT / "graph" / "ontology.yaml"
KEY = re.compile(r"^[a-z0-9][a-z0-9-]{0,58}$")
TABLE = re.compile(r"^(clean|kpi)\.[a-z_][a-z0-9_]*$")
MAX_TABLES = 30

# The tables every dataset of this use case has, so an area can be defined before the first run.
STANDARD_TABLES = (
    "clean.retailers",
    "clean.stores",
    "clean.products",
    "clean.deductions",
    "clean.visits",
    "clean.sales_weekly",
    "clean.load_issues",
    "kpi.store_month_compliance",
    "kpi.agreement_month_compliance",
    "kpi.promo_sales_lift",
    "kpi.dispute_ledger",
    "kpi.approved_kpis",
)

# The statement's own use case, as a Subject Area. It exists so a canvas, a Playground question and the
# library can name it, but it is not a business view: no KPI is suggested or approved for it, so the semantic
# layer and the KPI suggestions are never told to serve it (see `area_scopes`).
STATEMENT_SUBJECT = "shelfguard-report"

# The terms in force are a step's output, not a table. The recommendations read them under this name
# (blocks/recommend_actions_agent/terms.py) for the Subject Area that reports on them.
AGREEMENTS = "agreements"
AGREEMENTS_AREA = "key-account-management/promotion-agreements"

# The statement's two users and the subject areas each looks at (ids match service/studio.py).
BUILTIN: tuple[dict[str, Any], ...] = (
    {
        "key": "commercial-finance",
        "name": "Commercial finance",
        "user": "Deductions analyst",
        "description": "Recover promotion fees that retailers deducted without earning them.",
        "subjects": (
            {
                "key": "shelfguard-report",
                "name": "ShelfGuard Report",
                "problem": "Dispute promotion deductions that were not earned: match each deduction to its agreement, check the proof the promotion ran, file within the limit and send the rest to the analyst.",
                "tables": [
                    "clean.deductions",
                    "clean.retailers",
                    "clean.stores",
                    "clean.products",
                    "clean.visits",
                    "clean.sales_weekly",
                    "kpi.store_month_compliance",
                    "kpi.agreement_month_compliance",
                    "kpi.dispute_ledger",
                ],
            },
            {
                "key": "promotion-deductions",
                "name": "Promotion deductions",
                "problem": "Decide which retailer deductions were not earned, how much to dispute and which to file within the limit.",
                "tables": [
                    "clean.deductions",
                    "clean.retailers",
                    "clean.stores",
                    "clean.products",
                    "clean.visits",
                    "kpi.store_month_compliance",
                    "kpi.agreement_month_compliance",
                ],
            },
            {
                "key": "dispute-recovery",
                "name": "Dispute recovery",
                "problem": "Follow the disputes that were filed: how much was filed, what is still waiting and what was recovered.",
                "tables": ["kpi.dispute_ledger", "clean.deductions", "clean.retailers"],
            },
            {
                "key": "recovery-forecast",
                "name": "Recovery forecast",
                "problem": "See what the cases held for the analyst are likely to recover and why, so the team starts with the ones worth most.",
                "tables": [
                    "kpi.recovery_forecast",
                    "clean.deductions",
                    "clean.retailers",
                    "kpi.agreement_month_compliance",
                ],
            },
            {
                "key": "promotion-roi",
                "name": "Promotion ROI",
                "problem": "See whether each promotion earned back its fee: which to extend, which to renegotiate and where poor execution cost revenue. Supporting evidence only: it never decides a deduction.",
                "tables": [
                    "kpi.promo_roi",
                    "clean.sales_weekly",
                    "kpi.store_month_compliance",
                ],
            },
            {
                "key": "promotion-pass-through",
                "name": "Promotion pass-through",
                "problem": "See how much of the money paid for price cuts reached shoppers, how much the retailer did not pass on, and what to ask for in the next contract. An estimate to negotiate with: it never decides a deduction.",
                "tables": [
                    "kpi.promo_pass_through",
                    "clean.products",
                    "clean.retailers",
                ],
            },
            {
                "key": "revenue-opportunities",
                "name": "Revenue opportunities",
                "problem": "See where the money is: which open disputes are worth working and how likely each is to be won, which retailers' deductions turned unusual, which stores to visit next month, and which promotions to extend or renegotiate. Estimates to plan with: it never decides a deduction.",
                "tables": [
                    "kpi.recovery_scores",
                    "kpi.deduction_anomalies",
                    "kpi.store_visit_plan",
                    "kpi.promo_roi",
                ],
            },
        ),
    },
    {
        "key": "key-account-management",
        "name": "Key account management",
        "user": "Key account manager",
        "description": "Make sure the promotions agreed with each retailer run in the stores.",
        "subjects": (
            {
                "key": "promotion-agreements",
                "name": "Promotion agreements",
                "problem": "Know which agreements exist for each retailer, with which terms and amendments.",
                "tables": ["clean.retailers", "clean.stores", "clean.products"],
            },
            {
                "key": "store-execution",
                "name": "Store execution",
                "problem": "Check that each promotion was in the stores: displays, shelf share, promotional price and stock.",
                "tables": [
                    "clean.visits",
                    "clean.stores",
                    "kpi.store_month_compliance",
                    "kpi.agreement_month_compliance",
                ],
            },
            {
                "key": "promotion-reorder",
                "name": "Promotion reorder",
                "problem": "See how much to reorder for each promotion proposed for extension, and which stores ran out of stock. A quantity to plan with: it never decides a deduction.",
                "tables": [
                    "kpi.promo_reorder",
                    "clean.sales_weekly",
                    "clean.visits",
                ],
            },
            {
                "key": "sales-performance",
                "name": "Sales performance",
                "problem": "See whether promotions lift sales. Supporting evidence only: it never decides a deduction.",
                "tables": [
                    "clean.sales_weekly",
                    "clean.products",
                    "kpi.promo_sales_lift",
                ],
            },
        ),
    },
)


class InsightError(ValueError):
    """Something a person asked for that cannot be done, in words they can act on."""


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:50]


# --- business and subject areas -------------------------------------------------------


def seed_areas(db: Session) -> None:
    """Make sure the statement's own areas exist. Idempotent; never touches an area a person made."""
    for area in BUILTIN:
        row = db.scalar(select(BusinessArea).where(BusinessArea.key == area["key"]))
        if row is None:
            row = BusinessArea(
                key=area["key"],
                name=area["name"],
                description=area["description"],
                user_label=area["user"],
                builtin=True,
            )
            db.add(row)
            db.flush()
        # A built-in subject area that moved to another business area is removed from this one
        listed = {s["key"] for s in area["subjects"]}
        for stale in db.scalars(
            select(SubjectArea).where(
                SubjectArea.business_area_id == row.id,
                SubjectArea.builtin.is_(True),
                SubjectArea.key.not_in(listed),
            )
        ):
            db.delete(stale)
        for subject in area["subjects"]:
            have = db.scalar(
                select(SubjectArea).where(
                    SubjectArea.business_area_id == row.id,
                    SubjectArea.key == subject["key"],
                )
            )
            if have is None:
                db.add(
                    SubjectArea(
                        business_area_id=row.id,
                        key=subject["key"],
                        name=subject["name"],
                        problem=subject["problem"],
                        tables=list(subject["tables"]),
                        builtin=True,
                    )
                )


def known_tables(db: Session, dataset_id: int | None) -> set[str]:
    """Tables an area may name: the standard ones and any the latest semantic layer found."""
    found = set(STANDARD_TABLES)
    if dataset_id is not None:
        row = latest_semantic(db, dataset_id)
        if row is not None:
            found |= {e["table"] for e in row.model.get("entities", [])}
    return found


def area_tree(db: Session, dataset_id: int | None = None) -> list[dict[str, Any]]:
    counts: dict[tuple[str, str], dict[str, int]] = {}
    if dataset_id is not None:
        for kpi in db.scalars(
            select(KpiProposalRow).where(KpiProposalRow.dataset_id == dataset_id)
        ):
            slot = counts.setdefault((kpi.business_area, kpi.subject_area), {})
            slot[kpi.status] = slot.get(kpi.status, 0) + 1
    tree = []
    for ba in db.scalars(select(BusinessArea).order_by(BusinessArea.id)):
        subjects = []
        for sa in db.scalars(
            select(SubjectArea)
            .where(SubjectArea.business_area_id == ba.id)
            .order_by(SubjectArea.id)
        ):
            subjects.append(
                {
                    "key": sa.key,
                    "name": sa.name,
                    "description": sa.description,
                    "problem": sa.problem,
                    "tables": list(sa.tables),
                    "builtin": sa.builtin,
                    "kpis": counts.get((ba.name, sa.name), {}),
                }
            )
        tree.append(
            {
                "key": ba.key,
                "name": ba.name,
                "description": ba.description,
                "user": ba.user_label,
                "builtin": ba.builtin,
                "subjects": subjects,
            }
        )
    return tree


def create_business_area(
    db: Session, user: User, name: str, description: str, user_label: str
) -> BusinessArea:
    name = " ".join(name.split())
    key = slugify(name)
    if len(name) < 3 or not KEY.match(key):
        raise InsightError("Give the business area a name of at least three letters")
    if db.scalar(select(BusinessArea).where(BusinessArea.key == key)):
        raise InsightError(f"There is already a business area called '{name}'")
    row = BusinessArea(
        key=key,
        name=name[:120],
        description=description.strip()[:1000],
        user_label=user_label.strip()[:120],
        created_by=user.id,
    )
    db.add(row)
    db.flush()
    audit.record(db, user.id, "area.created", "business_area", row.id, name=name)
    return row


def create_subject_area(
    db: Session,
    user: User,
    business_key: str,
    name: str,
    description: str,
    problem: str,
    tables: list[str],
    dataset_id: int | None,
    copied_from: str = "",
) -> SubjectArea:
    ba = db.scalar(select(BusinessArea).where(BusinessArea.key == business_key))
    if ba is None:
        raise InsightError("There is no such business area")
    name = " ".join(name.split())
    key = slugify(name)
    if len(name) < 3 or not KEY.match(key):
        raise InsightError("Give the subject area a name of at least three letters")
    if len(problem.strip()) < 10:
        raise InsightError(
            "Say in a sentence what problem this subject area should solve: the KPI "
            "suggestions follow it"
        )
    if db.scalar(
        select(SubjectArea).where(
            SubjectArea.business_area_id == ba.id, SubjectArea.key == key
        )
    ):
        raise InsightError(f"'{ba.name}' already has a subject area called '{name}'")
    chosen = list(dict.fromkeys(t.strip().lower() for t in tables if t.strip()))
    known = known_tables(db, dataset_id)
    unknown = [t for t in chosen if not TABLE.match(t) or t not in known]
    if unknown:
        raise InsightError(
            f"These tables do not exist in the data: {', '.join(unknown[:5])}"
        )
    if len(chosen) > MAX_TABLES:
        raise InsightError(f"At most {MAX_TABLES} tables")
    row = SubjectArea(
        business_area_id=ba.id,
        key=key,
        name=name[:120],
        description=description.strip()[:1000],
        problem=problem.strip()[:2000],
        tables=chosen,
        copied_from=copied_from if KEY.match(copied_from) else "",
        created_by=user.id,
    )
    db.add(row)
    db.flush()
    audit.record(
        db, user.id, "area.subject_created", "subject_area", row.id,
        business=ba.name, name=name, tables=chosen,
    )  # fmt: skip
    return row


def update_subject_area(
    db: Session,
    user: User,
    business_key: str,
    subject_key: str,
    name: str,
    description: str,
    problem: str,
    tables: list[str],
    dataset_id: int | None,
) -> SubjectArea:
    """Edit a person-created subject while keeping its key and saved canvas references."""
    ba = db.scalar(select(BusinessArea).where(BusinessArea.key == business_key))
    if ba is None:
        raise InsightError("There is no such business area")
    row = db.scalar(
        select(SubjectArea).where(
            SubjectArea.business_area_id == ba.id, SubjectArea.key == subject_key
        )
    )
    if row is None:
        raise InsightError("There is no such subject area")
    if row.builtin:
        raise InsightError("Built-in subject areas cannot be edited")
    clean_name = " ".join(name.split())
    if len(clean_name) < 3:
        raise InsightError("Give the subject area a name of at least three letters")
    if any(
        other.id != row.id and other.name.casefold() == clean_name.casefold()
        for other in db.scalars(
            select(SubjectArea).where(SubjectArea.business_area_id == ba.id)
        )
    ):
        raise InsightError(
            f"'{ba.name}' already has a subject area called '{clean_name}'"
        )
    if len(problem.strip()) < 10:
        raise InsightError(
            "Say in a sentence what problem this subject area should solve"
        )
    chosen = list(dict.fromkeys(t.strip().lower() for t in tables if t.strip()))
    known = known_tables(db, dataset_id)
    unknown = [t for t in chosen if not TABLE.match(t) or t not in known]
    if unknown:
        raise InsightError(
            f"These tables do not exist in the data: {', '.join(unknown[:5])}"
        )
    if len(chosen) > MAX_TABLES:
        raise InsightError(f"At most {MAX_TABLES} tables")
    row.name = clean_name[:120]
    row.description = description.strip()[:1000]
    row.problem = problem.strip()[:2000]
    row.tables = chosen
    for kpi in db.scalars(
        select(KpiProposalRow).where(
            KpiProposalRow.area_key == f"{business_key}/{subject_key}"
        )
    ):
        kpi.subject_area = row.name
    db.flush()
    audit.record(
        db,
        user.id,
        "area.subject_updated",
        "subject_area",
        row.id,
        business=business_key,
        name=row.name,
        tables=chosen,
    )
    return row


def delete_subject_area(
    db: Session, user: User, business_key: str, subject_key: str
) -> list[int]:
    """Remove a custom area and its saved canvases from use cases that selected it."""
    ba = db.scalar(select(BusinessArea).where(BusinessArea.key == business_key))
    if ba is None:
        raise InsightError("There is no such business area")
    row = db.scalar(
        select(SubjectArea).where(
            SubjectArea.business_area_id == ba.id, SubjectArea.key == subject_key
        )
    )
    if row is None:
        raise InsightError("There is no such subject area")
    if row.builtin:
        raise InsightError("Built-in subject areas cannot be deleted")
    uses = [
        use_case
        for use_case in db.scalars(select(UseCase))
        if use_case.spec.get("area") == business_key
        and (
            subject_key in (use_case.spec.get("subjects") or [])
            or f"{business_key}:{subject_key}"
            in (use_case.spec.get("subjectGraphs") or {})
        )
    ]
    changed = []
    key = f"{business_key}:{subject_key}"
    for use_case in uses:
        spec = dict(use_case.spec)
        saved = dict(spec.get("subjectGraphs") or {})
        saved.pop(key, None)
        spec["subjectGraphs"] = saved
        subjects = [
            item for item in (spec.get("subjects") or []) if item != subject_key
        ]
        if subject_key in (spec.get("subjects") or []):
            if use_case.live_enabled:
                studio_state.log(
                    spec, f"Switched off: Subject Area {row.name} was deleted"
                )
            spec["subjects"] = subjects
            spec["subjectsPicked"] = bool(subjects)
            spec["graph"] = (
                saved.get(f"{business_key}:{subjects[0]}") if subjects else None
            )
            spec["stage"] = "draft"
            spec["paused"] = False
            use_case.settings = {}
            use_case.live_enabled = False
        use_case.spec = spec
        use_case.version += 1
        changed.append(use_case.id)
    db.execute(
        delete(KpiProposalRow).where(
            KpiProposalRow.area_key == f"{business_key}/{subject_key}"
        )
    )
    db.execute(
        delete(RecommendationRow).where(
            RecommendationRow.area_key == f"{business_key}/{subject_key}"
        )
    )
    db.delete(row)
    db.flush()
    audit.record(
        db,
        user.id,
        "area.subject_deleted",
        "subject_area",
        row.id,
        business=business_key,
        name=row.name,
        usecases=changed,
    )
    return changed


Scope = tuple[str, list[str]]


def canvas_scope(spec: dict[str, Any] | None) -> Scope | None:
    """The Business Area and Subject Area(s) the canvas stands for: what the semantic layer and the
    KPI proposals serve. None (every area) when the use case names none."""
    if not spec or not spec.get("area"):
        return None
    return str(spec["area"]), [str(s) for s in spec.get("subjects") or []]


def _in_scope(ba: BusinessArea, sa: SubjectArea, scope: Scope | None) -> bool:
    if scope is None:
        return True
    area, subjects = scope
    if ba.key != area:
        return False
    # The ones picked on the canvas, and the ones a person added to this Business Area
    return not subjects or sa.key in subjects or not sa.builtin


def area_scopes(
    db: Session, scope: Scope | None = None, statement: bool = False
) -> list[dict[str, Any]]:
    """What the semantic layer and the KPI proposals are told to serve: the canvas's Business Area
    and Subject Area(s), or every area when `scope` is None or names nothing that exists.
    statement: also the statement's own area, which takes recommendations but no KPI proposals."""
    seed_areas(db)  # an area added to the statement's own list shows without a restart
    found = []
    for ba in db.scalars(select(BusinessArea).order_by(BusinessArea.id)):
        for sa in db.scalars(
            select(SubjectArea)
            .where(SubjectArea.business_area_id == ba.id)
            .order_by(SubjectArea.id)
        ):
            if sa.builtin and sa.key == STATEMENT_SUBJECT and not statement:
                continue
            if not _in_scope(ba, sa, scope):
                continue
            found.append(
                {
                    "business_area": ba.name,
                    "subject_area": sa.name,
                    "description": sa.description,
                    "problem": sa.problem,
                    "tables": list(sa.tables),
                    "user": ba.user_label,
                    "key": f"{ba.key}/{sa.key}",
                }
            )
    if not found and scope is not None:
        return area_scopes(db, None, statement)
    return found


def area_key_of(db: Session, business: str, subject: str) -> str:
    ba = db.scalar(select(BusinessArea).where(BusinessArea.name == business))
    if ba is None:
        return slugify(business)
    sa = db.scalar(
        select(SubjectArea).where(
            SubjectArea.business_area_id == ba.id, SubjectArea.name == subject
        )
    )
    return f"{ba.key}/{sa.key if sa else slugify(subject)}"


# --- what the run is told, and what it produced ---------------------------------------


def latest_semantic(db: Session, dataset_id: int) -> SemanticModelRow | None:
    return db.scalars(
        select(SemanticModelRow)
        .where(SemanticModelRow.dataset_id == dataset_id)
        .order_by(SemanticModelRow.id.desc())
        .limit(1)
    ).first()


def saved_advice(
    db: Session, dataset_id: int, use_case_id: int | None
) -> list[RecommendationRow]:
    """The recommendations kept for one use case on one dataset: another canvas's are never used."""
    return list(
        db.scalars(
            select(RecommendationRow)
            .where(
                RecommendationRow.dataset_id == dataset_id,
                RecommendationRow.use_case_id == use_case_id,
            )
            .order_by(RecommendationRow.id)
        )
    )


def advice_areas(
    db: Session, scope: Scope | None, linked: set[str] | None = None
) -> list[dict[str, Any]]:
    """The Subject Area(s) the recommendations are written for: the canvas's own. The areas a person
    made in the same Business Area have canvases, and recommendations, of their own.
    linked: what the steps drawn into the recommendations card make, read beside the area's own.
    Only tables some Subject Area reports on count; a step's working tables do not."""
    found = area_scopes(db, scope, statement=True)
    for area in found:
        if area["key"] == AGREEMENTS_AREA:
            area["tables"] = [AGREEMENTS, *area["tables"]]
    if scope is None:
        return found
    own = {f"{scope[0]}/{subject}" for subject in scope[1]}
    mine = [a for a in found if a["key"] in own] or found
    if linked:
        reported = {
            t for tables in db.scalars(select(SubjectArea.tables)) for t in tables
        } | {AGREEMENTS}
        for area in mine:
            if area["tables"]:  # none listed means the area reads every table already
                area["linked"] = sorted((linked & reported) - set(area["tables"]))
    return mine


def advice_view(row: RecommendationRow) -> dict[str, Any]:
    """One area's recommendations as the report shows them."""
    return {
        "areaKey": row.area_key,
        "source": row.source,
        "runId": row.run_id,
        "writtenAt": row.written_at.isoformat(),
        "note": row.content.get("note", ""),
        "reading": row.content.get("reading", ""),
        "items": row.content.get("items", []),
    }


def kpi_json(row: KpiProposalRow) -> str:
    return json.dumps(
        {
            "id": row.kpi_id,
            "name": row.name,
            "business_area": row.business_area,
            "subject_area": row.subject_area,
            "unit": row.unit,
            "direction": row.direction,
            "grain": row.grain,
            "definition": row.definition,
            "sql": row.sql,
            "sources": row.sources,
        }
    )


def run_settings(
    db: Session,
    dataset: Dataset,
    *,
    force_agent: bool = False,
    force_recommend: bool = False,
    scope: Scope | None = None,
    use_case_id: int | None = None,
    linked: set[str] | None = None,
) -> dict[str, dict[str, Any]]:
    """Settings the insight steps get from the database for one run. force_agent asks for new KPI
    suggestions, force_recommend for new recommendations, even when nothing changed. linked: the
    KPI tables of the steps drawn into the recommendations card."""
    kpis = list(
        db.scalars(
            select(KpiProposalRow).where(KpiProposalRow.dataset_id == dataset.id)
        )
    )
    found = area_scopes(db, scope)
    served = {a["key"] for a in found}
    areas = [json.dumps({k: v for k, v in a.items() if k != "key"}) for a in found]
    saved = latest_semantic(db, dataset.id)
    draft = saved.draft if saved is not None else {}
    return {
        "semantic": {
            "areas": areas,
            "ontology": ONTOLOGY.read_text("utf-8"),
            "previous": json.dumps(draft) if draft.get("draft") else "",
        },
        "proposals": {
            "areas": areas,
            "existing": [
                kpi_json(k) for k in kpis if k.status in ("approved", "rejected")
            ],
            "skip_agent_for": str(draft.get("agent_for", "")),
            "force_agent": force_agent,
        },
        # Only the KPIs approved for this canvas's Business Area and Subject Area(s)
        "approved": {
            "approved": [
                kpi_json(k)
                for k in kpis
                if k.status == "approved" and (scope is None or k.area_key in served)
            ]
        },
        "recommend": {
            "areas": [json.dumps(a) for a in advice_areas(db, scope, linked)],
            "previous": json.dumps(
                [r.content for r in saved_advice(db, dataset.id, use_case_id)]
            ),
            "force_agent": force_recommend,
        },
    }


def persist(
    db: Session,
    run: Run,
    dataset: Dataset,
    outputs: dict[str, Any],
    scope: Scope | None = None,
) -> dict[str, int]:
    """Keep the semantic layer and the KPI proposals a run produced, and the values of the
    approved KPIs it computed."""
    made = {"semantic": 0, "proposed": 0, "computed": 0, "advised": 0}
    sem = outputs.get("semantic")
    if sem is not None:
        previous = latest_semantic(db, dataset.id)
        digest = sem.schema_hash
        draft = sem.draft or (
            previous.draft
            if previous is not None and previous.schema_hash == digest
            else {}
        )
        model = sem.semantic.model_dump(mode="json")
        if previous is not None and previous.schema_hash == digest:
            previous.model, previous.draft, previous.run_id = model, draft, run.id
            previous.source = sem.semantic.source
        else:
            db.add(
                SemanticModelRow(
                    dataset_id=dataset.id,
                    run_id=run.id,
                    source=sem.semantic.source,
                    schema_hash=digest,
                    model=model,
                    draft=draft,
                )
            )
        made["semantic"] = 1
    prop = outputs.get("proposals")
    if prop is not None:
        # The suggestions are this run's list: earlier ones nobody decided on are replaced, not piled up.
        # A KPI that was approved or turned down is a decision and stays.
        # Only inside what this run served: another canvas's suggestions are not its to replace.
        now = {p.id for p in prop.proposals}
        served = {a["key"] for a in area_scopes(db, scope)}
        for old in db.scalars(
            select(KpiProposalRow).where(
                KpiProposalRow.dataset_id == dataset.id,
                KpiProposalRow.status == "proposed",
            )
        ):
            if old.kpi_id not in now and old.area_key in served:
                db.delete(old)
        for p in prop.proposals:
            row = db.scalar(
                select(KpiProposalRow).where(
                    KpiProposalRow.dataset_id == dataset.id,
                    KpiProposalRow.kpi_id == p.id,
                )
            )
            fields = {
                "business_area": p.business_area[:120],
                "subject_area": p.subject_area[:120],
                "area_key": area_key_of(db, p.business_area, p.subject_area)[:120],
                "name": p.name[:160],
                "unit": p.unit[:60],
                "direction": p.direction[:20],
                "grain": p.grain[:200],
                "definition": p.definition,
                "sql": p.sql,
                "sources": list(p.sources),
                "rationale": p.rationale,
                "rows": p.rows,
                "sample": p.sample,
                "origin": p.origin,
            }
            if row is None:
                db.add(
                    KpiProposalRow(
                        dataset_id=dataset.id,
                        kpi_id=p.id,
                        value=p.value,
                        proposed_run_id=run.id,
                        **fields,
                    )
                )
                made["proposed"] += 1
            elif row.status == "proposed":
                for key, value in fields.items():
                    setattr(row, key, value)
                row.value, row.proposed_run_id = p.value, run.id
            # An approved or rejected KPI keeps the definition that was decided on.
        if prop.agent_areas and sem is not None:
            latest = latest_semantic(db, dataset.id)
            if latest is not None:
                latest.draft = {**latest.draft, "agent_for": sem.schema_hash}
    done = outputs.get("approved")
    if done is not None:
        for c in done.computed:
            row = db.scalar(
                select(KpiProposalRow).where(
                    KpiProposalRow.dataset_id == dataset.id,
                    KpiProposalRow.kpi_id == c.id,
                )
            )
            if row is not None:
                row.value, row.rows, row.computed_run_id = c.value, c.rows, run.id
                made["computed"] += 1
    advised = outputs.get("recommend")
    # A run that failed is not the one the report shows, so it leaves the last good run's advice
    if advised is not None and run.status == "ok":
        kept = {r.area_key: r for r in saved_advice(db, dataset.id, run.use_case_id)}
        for area in advised.areas:
            saved = kept.get(area.key)
            content = area.model_dump(mode="json")
            if saved is None:
                db.add(
                    RecommendationRow(
                        dataset_id=dataset.id,
                        use_case_id=run.use_case_id,
                        area_key=area.key[:125],
                        run_id=run.id,
                        source=area.source,
                        content=content,
                    )
                )
            else:
                saved.run_id, saved.source, saved.content = run.id, area.source, content
                if not area.reused:
                    saved.written_at = utcnow()
            made["advised"] += len(area.items)
    db.flush()
    return made


# --- the decision ---------------------------------------------------------------------


def decide(
    db: Session, user: User, row: KpiProposalRow, action: str, note: str
) -> KpiProposalRow:
    if user.role not in ("admin", "analyst"):
        raise InsightError("Only an admin or a deductions analyst decides on a KPI")
    if action not in ("approve", "reject", "reopen"):
        raise InsightError("The decision is approve, reject or reopen")
    target = {"approve": "approved", "reject": "rejected", "reopen": "proposed"}[action]
    if row.status == target:
        return row
    if action == "reject" and len(note.strip()) < 3:
        raise InsightError("Say in a few words why this KPI is turned down")
    row.status = target
    row.decided_by = user.id
    row.decided_at = utcnow()
    row.decision_note = note.strip()[:1000]
    audit.record(
        db, user.id, f"kpi.{target}", "kpi", row.id,
        kpi=row.kpi_id, area=f"{row.business_area} / {row.subject_area}",
    )  # fmt: skip
    return row


def kpi_view(row: KpiProposalRow) -> dict[str, Any]:
    return {
        "id": row.kpi_id,
        "name": row.name,
        "businessArea": row.business_area,
        "subjectArea": row.subject_area,
        "areaKey": row.area_key,
        "unit": row.unit,
        "direction": row.direction,
        "grain": row.grain,
        "definition": row.definition,
        "sql": row.sql,
        "sources": row.sources,
        "rationale": row.rationale,
        "value": row.value,
        "rows": row.rows,
        "sample": row.sample,
        "origin": row.origin,
        "status": row.status,
        "decidedAt": row.decided_at.isoformat() if row.decided_at else None,
        "decisionNote": row.decision_note,
        "computed": row.computed_run_id is not None,
        "proposedRunId": row.proposed_run_id,
        "computedRunId": row.computed_run_id,
    }


# --- what goes to Neo4j ---------------------------------------------------------------


def graph_areas(db: Session) -> list[dict[str, Any]]:
    return [
        {
            "key": a["key"],
            "name": a["name"],
            "user": a["user"],
            "subjects": [
                {k: s[k] for k in ("key", "name", "problem", "tables", "builtin")}
                for s in a["subjects"]
            ],
        }
        for a in area_tree(db)
    ]


def graph_kpis(db: Session, dataset: Dataset) -> list[dict[str, Any]]:
    return [
        {
            "id": k.kpi_id,
            "name": k.name,
            "status": k.status,
            "unit": k.unit,
            "definition": k.definition,
            "sql": k.sql,
            "grain": k.grain,
            "sources": list(k.sources),
            "area_key": k.area_key,
        }
        for k in db.scalars(
            select(KpiProposalRow).where(KpiProposalRow.dataset_id == dataset.id)
        )
    ]
