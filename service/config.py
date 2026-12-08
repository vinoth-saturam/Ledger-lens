"""Where things are, and the few settings the service takes from the environment."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Settings the web app never lets anyone change: they protect the statement's rules,
# the agent's permissions and the guardrails, or name a table that goes into SQL.
LOCKED_SETTINGS = frozenset(
    {
        "permissions",
        "guardrails",
        "hold_unclear",
        "limit_param",
        "fallback_limit_inr",
        "history_table",
    }
)


@dataclass(frozen=True)
class Config:
    database_url: str
    data_root: Path = ROOT / "data"
    outbox_root: Path = ROOT / "outbox" / "app"
    runs_root: Path = ROOT / "runs"
    usecase_path: Path = ROOT / "usecase" / "usecase.yaml"
    scorecard_path: Path = ROOT / "research" / "scorecard.md"
    allowed_origins: tuple[str, ...] = (
        "http://127.0.0.1:5173",
        "http://localhost:5173",
    )
    allowed_hosts: tuple[str, ...] = ("127.0.0.1", "localhost")
    session_hours: int = 8
    # "email": a registered email signs in with no password. Only for a machine nobody
    # else can reach. "password": the sign-in screen also asks for the password.
    sign_in: str = "password"
    cookie_secure: bool = False
    login_attempts: int = 5
    login_window_s: int = 300
    background_runs: bool = True
    frontend_dist: Path | None = field(default=ROOT / "frontend" / "dist")


def normalise_url(url: str) -> str:
    """Plain postgresql:// URLs use the psycopg 3 driver this project installs."""
    for prefix in ("postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix) :]
    return url


def _list(name: str, default: tuple[str, ...]) -> tuple[str, ...]:
    raw = os.environ.get(name, "")
    return tuple(v.strip() for v in raw.split(",") if v.strip()) or default


def from_env() -> Config:
    url = os.environ.get("APP_DATABASE_URL", "").strip()
    if not url:
        raise RuntimeError(
            "APP_DATABASE_URL is not set. Run service/setup_db.sh once, or add it to .env."
        )
    sign_in = os.environ.get("APP_SIGN_IN", "").strip().lower() or "email"
    hosts = _list("APP_ALLOWED_HOSTS", Config.allowed_hosts)
    if sign_in not in ("email", "password"):
        raise RuntimeError("APP_SIGN_IN is 'email' or 'password'")
    if sign_in == "email" and not set(hosts) <= set(Config.allowed_hosts):
        raise RuntimeError(
            "APP_SIGN_IN=email is for this machine only. Set APP_SIGN_IN=password "
            "before allowing other host names."
        )
    return Config(
        database_url=normalise_url(url),
        sign_in=sign_in,
        allowed_origins=_list("APP_ALLOWED_ORIGINS", Config.allowed_origins),
        allowed_hosts=hosts,
        session_hours=int(os.environ.get("APP_SESSION_HOURS") or 8),
        cookie_secure=os.environ.get("APP_COOKIE_SECURE", "").lower() == "true",
    )
