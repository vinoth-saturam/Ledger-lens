"""One line in the audit trail for every change a person or a run makes."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from service.models import AuditEntry
from usecase.model_guard import redact


def record(
    db: Session,
    user_id: int | None,
    action: str,
    entity: str,
    entity_id: object = "",
    **detail: Any,
) -> None:
    db.add(
        AuditEntry(
            user_id=user_id,
            action=action,
            entity=entity,
            entity_id=str(entity_id),
            detail={
                k: redact(v) if isinstance(v, str) else v for k, v in detail.items()
            },
        )
    )
