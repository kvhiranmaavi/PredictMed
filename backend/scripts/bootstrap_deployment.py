"""Provision password-protected demo accounts; seed explicitly fictional records once.

Only run on a fresh prototype database. Credentials come from hosting environment
variables and are never logged or overwritten on a subsequent boot.
"""
import os
from datetime import datetime, timezone

from sqlalchemy import select

from app.core.auth import hash_password
from app.db import SessionLocal, require_database_url
from app.db.models import ImportedMember, ImportJob, UserAccount
from app.services.import_service import create_job, validate_job, process_job

DEMO_FILENAME = "predictmed-fictional-demo.csv"
DEMO_CSV = b"""member_id,full_name,age,sex,egfr,observed_at,unit,diabetes,hypertension
DEMO-001,Fictional member 1,62,female,48,2026-01-01,mL/min/1.73m2,1,1
DEMO-002,Fictional member 2,55,male,72,2026-01-01,mL/min/1.73m2,1,0
DEMO-003,Fictional member 3,70,female,36,2026-01-01,mL/min/1.73m2,0,1
DEMO-004,Fictional member 4,45,male,91,2026-01-01,mL/min/1.73m2,0,0
"""


def provision(session, username: str, password: str, role: str) -> None:
    if not 3 <= len(username) <= 64 or not 12 <= len(password) <= 256:
        raise RuntimeError("Configure demo username and a strong password of 12–256 characters.")
    account = session.get(UserAccount, username)
    if account is None:
        now = datetime.now(timezone.utc)
        session.add(UserAccount(username=username, password_hash=hash_password(password), role=role,
                                is_active=True, full_name=f"Demo {role}", created_at=now, updated_at=now))
        session.commit()
    elif account.role != role or not account.is_active:
        raise RuntimeError("Existing demo account has unexpected permissions; refusing to modify it.")


def seed_demo(session, admin: str) -> None:
    if session.scalar(select(ImportedMember.member_id).limit(1)) is not None:
        return  # Never mix a deployment seed into an existing populated database.
    job = session.scalar(select(ImportJob).where(ImportJob.file_name == DEMO_FILENAME).order_by(ImportJob.uploaded_at.desc()))
    if job is None:
        job = create_job(session, admin, DEMO_FILENAME, DEMO_CSV, "Fictional demonstration data")
    if job.status == "completed":
        return
    if job.status != "validated":
        result = validate_job(session, job)
        if result["status"] != "validated" or result["invalid_count"] != 0:
            raise RuntimeError("Fictional demonstration import failed validation.")
    processed = process_job(session, job)
    if processed.status != "completed" or processed.failed_count:
        raise RuntimeError("Fictional demonstration import failed processing.")


def main():
    require_database_url()
    if len(os.environ.get("JWT_SECRET", "")) < 32:
        raise RuntimeError("JWT_SECRET must contain at least 32 characters.")
    admin = os.environ.get("PREDICTMED_ADMIN_USERNAME", "demo-admin")
    reviewer = os.environ.get("PREDICTMED_REVIEWER_USERNAME", "demo-doctor")
    with SessionLocal() as session:
        provision(session, admin, os.environ.get("PREDICTMED_ADMIN_PASSWORD", ""), "admin")
        provision(session, reviewer, os.environ.get("PREDICTMED_REVIEWER_PASSWORD", ""), "doctor")
        if os.environ.get("PREDICTMED_SEED_DEMO") == "1":
            seed_demo(session, admin)
    print("Deployment account provisioning complete. Credentials were not logged.")


if __name__ == "__main__":
    main()
