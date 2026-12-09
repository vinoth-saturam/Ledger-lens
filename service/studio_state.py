"""The use case as the Studio stores it: stage and history live in its own JSON."""

from __future__ import annotations

import time
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from service.models import AppConfig, UseCase

# Only the server sets these: they say what really happened.
SERVER_KEYS = ("stage", "sandboxAt", "liveAt", "paused", "history")


def now_ms() -> int:
    return int(time.time() * 1000)


def log(spec: dict[str, Any], text: str) -> None:
    spec["history"] = [*spec.get("history", []), {"at": now_ms(), "text": text}][-100:]


def refused(use_case: UseCase, text: str) -> None:
    """Put a use case back to draft and say why in its history."""
    spec = dict(use_case.spec)
    spec["stage"] = "draft"
    spec.pop("liveAt", None)
    log(spec, text)
    use_case.spec = spec
    use_case.version += 1
    use_case.live_enabled = False


def sync_live(db: Session, app: AppConfig) -> None:
    """The installation is live while any use case is."""
    db.flush()
    live = select(UseCase.id).where(UseCase.live_enabled.is_(True))
    app.live_enabled = db.scalar(live) is not None
