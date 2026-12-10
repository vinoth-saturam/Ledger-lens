"""Create the first admin from ADMIN_EMAIL / ADMIN_PASSWORD, only if that user does not exist.

An existing user is never touched, so a restart cannot reset a password the admin changed.
"""

from __future__ import annotations

import os
import sys

from sqlalchemy import select

from service.config import from_env
from service.db import make_engine, make_sessions
from service.manage import create_user
from service.models import User


def main() -> int:
    email = os.environ.get("ADMIN_EMAIL", "").strip().lower()
    password = os.environ.get("ADMIN_PASSWORD", "")
    if not email or not password:
        print("ADMIN_EMAIL / ADMIN_PASSWORD not set: no admin created.")
        return 0
    url = from_env().database_url
    engine = make_engine(url)
    with make_sessions(engine).begin() as db:
        exists = db.scalar(select(User).where(User.email == email)) is not None
    engine.dispose()
    if exists:
        print(f"Admin {email} already exists.")
        return 0
    name = os.environ.get("ADMIN_NAME", "").strip() or email.split("@")[0]
    create_user(url, email, name, "admin", password)
    print(f"Created admin {email}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
