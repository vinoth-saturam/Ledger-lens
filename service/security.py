"""Passwords, server-side sessions and a small login throttle. Standard library only."""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import secrets
import threading
import time

from sqlalchemy import delete
from sqlalchemy.orm import Session

from service.models import AuthSession, User, utcnow

_N, _R, _P = 2**14, 8, 1
MIN_PASSWORD = 10


def hash_password(password: str) -> str:
    if len(password) < MIN_PASSWORD:
        raise ValueError(f"a password needs at least {MIN_PASSWORD} characters")
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P)
    return f"scrypt${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, salt, digest = stored.split("$")
        found = hashlib.scrypt(
            password.encode(), salt=bytes.fromhex(salt), n=_N, r=_R, p=_P
        )
    except ValueError:
        return False
    return hmac.compare_digest(found.hex(), digest)


UNKNOWN_USER_HASH = hash_password(secrets.token_urlsafe(24))


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def start_session(db: Session, user: User, hours: int) -> str:
    """Create a session and return the token. Only its hash is stored."""
    db.execute(delete(AuthSession).where(AuthSession.expires_at < utcnow()))
    token = secrets.token_urlsafe(32)
    db.add(
        AuthSession(
            token_hash=_token_hash(token),
            user_id=user.id,
            expires_at=utcnow() + dt.timedelta(hours=hours),
        )
    )
    return token


def session_user(db: Session, token: str | None) -> User | None:
    if not token:
        return None
    row = db.get(AuthSession, _token_hash(token))
    if row is None:
        return None
    expires = row.expires_at
    if expires.tzinfo is None:  # SQLite drops the zone
        expires = expires.replace(tzinfo=dt.UTC)
    if expires < utcnow():
        return None
    user = db.get(User, row.user_id)
    return user if user is not None and user.active else None


def end_session(db: Session, token: str | None) -> None:
    if token:
        db.execute(
            delete(AuthSession).where(AuthSession.token_hash == _token_hash(token))
        )


def end_user_sessions(db: Session, user_id: int) -> None:
    db.execute(delete(AuthSession).where(AuthSession.user_id == user_id))


class Throttle:
    """At most `attempts` failed logins per key inside `window` seconds."""

    def __init__(self, attempts: int, window: int) -> None:
        self.attempts, self.window = attempts, window
        self._failures: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def blocked(self, key: str) -> bool:
        with self._lock:
            since = time.monotonic() - self.window
            recent = [t for t in self._failures.get(key, []) if t > since]
            self._failures[key] = recent
            return len(recent) >= self.attempts

    def failed(self, key: str) -> None:
        with self._lock:
            self._failures.setdefault(key, []).append(time.monotonic())

    def clear(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)
