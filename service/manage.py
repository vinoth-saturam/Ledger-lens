"""Set-up commands.

    python -m service.manage migrate
    python -m service.manage warehouse-init
    python -m service.manage create-user --email a@b.com --name "A B" --role admin

Without --generate the password is asked for on the terminal.
"""

from __future__ import annotations

import argparse
import getpass
import secrets
from pathlib import Path

from alembic import command
from alembic.config import Config as AlembicConfig
from sqlalchemy import select

from service import audit, security
from service.config import from_env
from service.db import make_engine, make_sessions
from service.models import ROLES, User

MIGRATIONS = Path(__file__).resolve().parent / "migrations"


def alembic_config(url: str) -> AlembicConfig:
    config = AlembicConfig()
    config.set_main_option("script_location", str(MIGRATIONS))
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return config


def migrate(url: str) -> None:
    command.upgrade(alembic_config(url), "head")


def create_user(url: str, email: str, name: str, role: str, password: str) -> bool:
    """Add the user, or reset the password and role if the email exists."""
    email = email.strip().lower()
    hashed = security.hash_password(password)
    engine = make_engine(url)
    with make_sessions(engine).begin() as db:
        user = db.scalar(select(User).where(User.email == email))
        created = user is None
        if user is None:
            user = User(email=email, name=name, role=role, password_hash=hashed)
            db.add(user)
        else:
            user.name, user.role, user.active = name, role, True
            user.password_hash = hashed
            security.end_user_sessions(db, user.id)
        db.flush()
        audit.record(
            db, None, "user.created" if created else "user.reset", "user", user.id,
            role=role,
        )  # fmt: skip
    engine.dispose()
    return created


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("migrate", help="create or update the tables")
    commands.add_parser(
        "warehouse-init", help="check the warehouse database and create its log table"
    )
    user = commands.add_parser("create-user", help="add a user or reset a password")
    user.add_argument("--email", required=True)
    user.add_argument("--name", default="")
    user.add_argument("--role", choices=ROLES, default="analyst")
    user.add_argument(
        "--generate", action="store_true", help="print a random password once"
    )
    args = parser.parse_args()
    config = from_env()
    url = config.database_url
    if args.command == "warehouse-init":
        from service.warehouse import Warehouse

        warehouse = Warehouse(config.stores.warehouse_url)
        if not warehouse.configured:
            raise SystemExit(
                "WAREHOUSE_DATABASE_URL is not set. Run: bash service/setup_warehouse.sh"
            )
        warehouse.init()
        info = warehouse.status()
        print(info["detail"] if info["connected"] else f"Warehouse: {info['detail']}")
        return
    if args.command == "migrate":
        migrate(url)
        print("Database is up to date.")
        return
    if args.generate:
        password = secrets.token_urlsafe(12)
    else:
        password = getpass.getpass("Password (10 characters or more): ")
        if password != getpass.getpass("Repeat it: "):
            raise SystemExit("The passwords differ.")
    try:
        created = create_user(
            url, args.email, args.name or args.email.split("@")[0], args.role, password
        )
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    print(f"{'Created' if created else 'Updated'} {args.role} {args.email.lower()}")
    if args.generate:
        print(f"Password (shown once): {password}")


if __name__ == "__main__":
    main()
