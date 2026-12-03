#!/usr/bin/env python3
"""Create a dashboard user (or reset an existing user's password).

    python scripts/create_user.py alice --role admin
    python scripts/create_user.py bob --role viewer      # read-only: cannot change or delete anything

The password is read interactively (or from $NEW_USER_PASSWORD) and stored hashed.
"""
import argparse
import getpass
import os
import sys

import _common  # noqa: F401

from app.config import get_settings
from app.database.connection import make_engine, make_session_factory, session_scope
from app.database.models import User
from app.database.repositories import UserRepository
from app.utils.security import hash_password


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("username")
    ap.add_argument("--role", choices=["admin", "viewer"], default="admin")
    args = ap.parse_args()
    password = os.environ.get("NEW_USER_PASSWORD") or getpass.getpass("Password: ")
    if len(password) < 8:
        print("Password must be at least 8 characters", file=sys.stderr)
        return 1
    settings = get_settings()
    sf = make_session_factory(make_engine(settings.database_url))
    with session_scope(sf) as db:
        repo = UserRepository(db)
        user = repo.get_by_username(args.username)
        digest = hash_password(password, settings.password_hash_iterations)
        if user is None:
            repo.add(User(username=args.username, role=args.role, password_hash=digest))
            print(f"Created {args.role} '{args.username}'")
        else:
            user.password_hash, user.role = digest, args.role
            print(f"Updated '{args.username}' ({args.role})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
