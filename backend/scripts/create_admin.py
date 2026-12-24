"""Provision one local administrator after migrations; never hardcode passwords."""
import argparse
from datetime import datetime, timezone
from getpass import getpass

from app.core.auth import hash_password
from app.db import SessionLocal, require_database_url
from app.db.models import UserAccount


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("username")
    args = parser.parse_args()
    if not 3 <= len(args.username) <= 64:
        parser.error("Username must contain 3–64 characters")
    require_database_url()
    with SessionLocal() as session:
        if session.get(UserAccount, args.username) is not None:
            parser.error("Account already exists; no changes made")
        password = getpass("New password (at least 12 characters): ")
        if not 12 <= len(password) <= 256 or password != getpass("Confirm password: "):
            parser.error("Passwords do not match or have invalid length")
        now = datetime.now(timezone.utc)
        session.add(UserAccount(username=args.username, password_hash=hash_password(password),
                                role="admin", is_active=True, created_at=now, updated_at=now))
        session.commit()
    print("Administrator created.")


if __name__ == "__main__":
    main()
