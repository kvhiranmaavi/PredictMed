"""Focused disposable SQLite verification for Step 11."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from sqlalchemy import create_engine, event, inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
from app.core.auth import hash_password  # noqa: E402
from app.db.models import PatientHistoryRecord, PatientRecord, UserAccount  # noqa: E402


def main():
    with tempfile.TemporaryDirectory(prefix="predictmed-sqlite-") as tmp:
        db_path = Path(tmp) / "verify.db"
        url = f"sqlite:///{db_path.as_posix()}"
        env = os.environ.copy()
        env["DATABASE_URL"] = url
        subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, env=env, check=True)

        engine = create_engine(url, connect_args={"check_same_thread": False})
        @event.listens_for(engine, "connect")
        def enable_foreign_keys(connection, _record):
            connection.execute("PRAGMA foreign_keys=ON")

        inspector = inspect(engine)
        tables = set(inspector.get_table_names())
        assert {"patients", "patient_history", "users", "alembic_version"} <= tables
        assert inspector.get_pk_constraint("patients")["constrained_columns"] == ["member_key"]
        assert inspector.get_pk_constraint("users")["constrained_columns"] == ["username"]
        assert inspector.get_pk_constraint("patient_history")["constrained_columns"] == ["id"]
        fks = inspector.get_foreign_keys("patient_history")
        assert any(fk["referred_table"] == "patients" and fk["constrained_columns"] == ["member_key"] for fk in fks)
        assert {"username", "password_hash", "role"} == {c["name"] for c in inspector.get_columns("users")}

        with Session(engine) as session:
            patient = PatientRecord(member_key="TEMP", gender=1, age=50, cr=1.0, hypertension=0, prevalence_cvd=0, diabetes=0, use_raasi=0, use_ccb=0, use_diuretics=0)
            patient.history.append(PatientHistoryRecord(visit_month=0, egfr=60.0, equation_evidence="verification"))
            session.add(patient)
            session.add(UserAccount(username="temp-user", password_hash=hash_password("temporary-test-password"), role="doctor"))
            session.commit()
            assert len(session.get(PatientRecord, "TEMP").history) == 1
            assert session.get(UserAccount, "temp-user").password_hash != "temporary-test-password"

            session.add(PatientHistoryRecord(member_key="MISSING", visit_month=1, egfr=50.0, equation_evidence="verification"))
            try:
                session.commit()
            except IntegrityError:
                session.rollback()
            else:
                raise AssertionError("Invalid foreign key unexpectedly committed")
            assert session.query(PatientHistoryRecord).filter_by(member_key="MISSING").count() == 0
        print("Migration tables, keys, relationship, hashed user storage, and rollback verified.")
        engine.dispose()


if __name__ == "__main__":
    main()
