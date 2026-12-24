"""Create one local synthetic-only doctor account, without a password CLI argument."""
import argparse
import getpass
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from app.core.auth import hash_password
from app.db import engine, require_database_url
from app.db.models import DetectionImport, UserAccount
from app.services.canonical_store import STAGE_C_MANIFEST


def provision(session: Session, username: str, password: str):
    if not re.fullmatch(r"[A-Za-z0-9_-]{3,64}", username):
        raise ValueError("Username must be 3-64 ASCII letters, digits, hyphens or underscores")
    if not 12 <= len(password) <= 256:
        raise ValueError("Password must contain 12-256 characters")
    with session.begin():
        if session.get(DetectionImport, STAGE_C_MANIFEST) is None:
            raise ValueError("Import the pinned Stage C fixture first")
        if session.get(UserAccount, username) is not None:
            raise ValueError("Account already exists; no changes made")
        session.add(UserAccount(username=username, password_hash=hash_password(password), role="doctor"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--username", required=True)
    parser.add_argument("--confirm-synthetic-research", action="store_true")
    args = parser.parse_args()
    if not args.confirm_synthetic_research:
        parser.error("Explicit synthetic research confirmation is required")
    require_database_url()
    password = getpass.getpass("New research reviewer password: ")
    if getpass.getpass("Confirm password: ") != password:
        parser.error("Passwords do not match")
    try:
        with Session(engine) as session:
            provision(session, args.username, password)
    except (ValueError, IntegrityError) as exc:
        parser.error(str(exc) if isinstance(exc, ValueError) else "Account creation conflict")
    print("Research reviewer created. Configure PREDICTMED_RESEARCH_REVIEWERS before serving.")


if __name__ == "__main__":
    main()
