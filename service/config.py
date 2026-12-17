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
        "hold_ambiguous_model_matches",
        "limit_param",
        "fallback_limit_inr",
        "history_table",
        # The app fills these in from its database; nobody edits them in a properties panel
        "areas",
        "ontology",
        "previous",
        "existing",
        "approved",
        "skip_agent_for",
        "force_agent",
        # What the recommendations may never show or say
        "withheld_columns",
        "blocked_phrases",
    }
)


@dataclass(frozen=True)
class Email:
    """Notification emails. "outbox": written to the outbox folder only (the default and
    the hackathon's rule). "smtp": also sent, and only to addresses on `allow`."""

    mode: str = "outbox"
    host: str = ""
    port: int = 587
    user: str = ""
    password: str = field(default="", repr=False)
    sender: str = "shelfguard@localhost"
    allow: tuple[str, ...] = ()  # addresses, or @domain


@dataclass(frozen=True)
class Stores:
    """The warehouse and the knowledge graph. Both are optional: without them the app works
    as before and the Studio says what is not connected. A run never fails because of them."""

    warehouse_url: str = ""
    neo4j_uri: str = ""
    neo4j_user: str = "neo4j"
    neo4j_password: str = field(default="", repr=False)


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
    email: Email = field(default_factory=Email)
    stores: Stores = field(default_factory=Stores)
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


def email_from_env() -> Email:
    def value(name: str) -> str:
        return os.environ.get(name, "").strip()

    mode = value("EMAIL_MODE").lower() or "outbox"
    if mode not in ("outbox", "smtp"):
        raise RuntimeError("EMAIL_MODE is 'outbox' or 'smtp'")
    allow = tuple(a.lower() for a in _list("EMAIL_ALLOWED_TO", ()))
    if mode == "smtp" and not (value("SMTP_HOST") and allow):
        raise RuntimeError("EMAIL_MODE=smtp needs SMTP_HOST and EMAIL_ALLOWED_TO")
    return Email(
        mode=mode,
        host=value("SMTP_HOST"),
        port=int(value("SMTP_PORT") or 587),
        user=value("SMTP_USER"),
        password=os.environ.get("SMTP_PASSWORD", ""),
        sender=value("SMTP_FROM") or value("SMTP_USER") or "shelfguard@localhost",
        allow=allow,
    )


def stores_from_env() -> Stores:
    def value(name: str) -> str:
        return os.environ.get(name, "").strip()

    warehouse = value("WAREHOUSE_DATABASE_URL")
    return Stores(
        warehouse_url=normalise_url(warehouse) if warehouse else "",
        neo4j_uri=value("NEO4J_URI"),
        neo4j_user=value("NEO4J_USER") or "neo4j",
        neo4j_password=os.environ.get("NEO4J_PASSWORD", ""),
    )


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
        email=email_from_env(),
        stores=stores_from_env(),
    )
