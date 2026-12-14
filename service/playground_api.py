"""The Playground's routes: what can be chosen as a scope, and a question asked of the whole application."""

from __future__ import annotations

import logging
import os
from typing import Any

from fastapi import APIRouter, Request
from sqlalchemy import select

from contract.model import ModelError
from service import audit, insights, playground, studio
from service.api import Cfg, Db, Me
from service.models import UseCase

logger = logging.getLogger("shelfguard.playground")
router = APIRouter(prefix="/api/playground")


@router.get("/scopes")
def scopes(db: Db, user: Me, useCase: int | None = None) -> dict[str, Any]:
    """What the person can narrow a question to: use cases, Business Areas with their Subject Areas, and KPIs."""
    dataset = studio.dataset_for_use_case(db, useCase)
    provider = os.environ.get("MODEL_PROVIDER", "").strip()
    return {
        "useCases": [
            {
                "id": u.id,
                "title": u.name or f"Use case {u.id}",
                "area": str((u.spec or {}).get("area", "")),
                "subjects": [str(s) for s in (u.spec or {}).get("subjects") or []],
                "stage": str((u.spec or {}).get("stage", "draft")),
            }
            for u in db.scalars(select(UseCase).order_by(UseCase.updated_at.desc()))
        ],
        "areas": [
            {
                "key": a["key"],
                "name": a["name"],
                "subjects": [
                    {"key": s["key"], "name": s["name"]} for s in a["subjects"]
                ],
            }
            for a in insights.area_tree(db)
        ],
        "kpis": [
            {
                "id": k.kpi_id,
                "name": k.name,
                "areaKey": k.area_key,
                "status": k.status,
                "value": k.value,
                "unit": k.unit,
            }
            for k in playground.kpi_rows(db, dataset)
        ],
        "dataset": dataset.name if dataset else None,
        "model": f"{provider}:{os.environ.get('MODEL_ID', '')}" if provider else "",
    }


@router.post("/ask")
def ask(
    body: playground.AskIn, request: Request, user: Me, config: Cfg
) -> dict[str, Any]:
    """The answer, written by the model from what this installation holds for the chosen scope.
    Any signed-in role may ask: it reads and explains, and changes nothing. With no usable model the reply says
    why and lists what the application holds on the question."""
    state = request.app.state
    if state.playground.blocked(str(user.id)):
        return {"source": "none", "reason": "too many questions in a few minutes"}
    state.playground.failed(str(user.id))  # every call counts, to bound the spend
    with state.sessions() as db:
        gathered = playground.gather(db, config, state, body.scope, body.question)
    reason = "no model is configured"
    model = None
    try:
        model = state.make_model()
        result = playground.ask(model, gathered, body, reason)
    except ModelError as exc:
        logger.warning("playground failed: %s", exc)
        result = playground.ask(None, gathered, body, "the model could not be reached")
        reason = "the model could not be reached"
        model = None
    if model is None:
        return {"source": "data", "reason": reason, **result}
    with state.sessions.begin() as db:
        audit.record(
            db, user.id, "playground.asked", "playground", 1,
            model=result["model"], cost_usd=result["cost_usd"],
            input_tokens=result.get("input_tokens", 0), output_tokens=result.get("output_tokens", 0),
        )  # fmt: skip
    return {"source": "model", **result}
