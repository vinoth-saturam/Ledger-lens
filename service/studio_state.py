"""The use case as the Studio stores it: stage and history live in its own JSON."""

from __future__ import annotations

import time
from typing import Any

from service.models import AppConfig

# Only the server sets these: they say what really happened.
SERVER_KEYS = ("stage", "sandboxAt", "liveAt", "paused", "history")


def now_ms() -> int:
    return int(time.time() * 1000)


def log(spec: dict[str, Any], text: str) -> None:
    spec["history"] = [*spec.get("history", []), {"at": now_ms(), "text": text}][-100:]


def refused(app: AppConfig, text: str) -> None:
    """Put a use case back to draft and say why in its history."""
    if app.studio is None:
        return
    spec = dict(app.studio)
    spec["stage"] = "draft"
    spec.pop("liveAt", None)
    log(spec, text)
    app.studio = spec
    app.studio_version += 1
