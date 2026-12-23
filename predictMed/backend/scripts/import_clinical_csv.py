"""Explicit, additive import of the documented baseline and history CSVs."""
import argparse
import math
import sys
from pathlib import Path

import pandas as pd
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.core.config import DATASET_DIR  # noqa: E402
from app.db import Base, engine, require_database_url  # noqa: E402
from app.db.models import PatientHistoryRecord, PatientRecord  # noqa: E402,F401


def clean(record):
    return {key: (None if pd.isna(value) or (isinstance(value, float) and not math.isfinite(value)) else value) for key, value in record.items()}


def run_import(session: Session, dataset_dir: Path = DATASET_DIR) -> dict[str, int]:
    base_path = dataset_dir / "clinical" / "baseline.csv"
    history_path = dataset_dir / "clinical" / "history.csv"
    if not base_path.is_file() or not history_path.is_file():
        raise FileNotFoundError("Both clinical/baseline.csv and clinical/history.csv are required")
    baseline = pd.read_csv(base_path).to_dict("records")
    history = pd.read_csv(history_path).to_dict("records")
    if any(not row.get("member_key") for row in baseline + history):
        raise ValueError("Missing member_key in import data")
    base_keys = [row["member_key"] for row in baseline]
    if len(base_keys) != len(set(base_keys)):
        raise ValueError("Duplicate member_key in baseline CSV")
    pairs = [(row["member_key"], row["visit_month"]) for row in history]
    if len(pairs) != len(set(pairs)):
        raise ValueError("Duplicate (member_key, visit_month) in history CSV")
    if not {row["member_key"] for row in history} <= set(base_keys):
        raise ValueError("History contains member_key values absent from baseline")

    counts = {"inserted": 0, "skipped": 0, "rejected": 0}
    with session.begin():
        existing = set(session.scalars(select(PatientRecord.member_key)).all())
        if existing:
            counts["skipped"] += len(baseline) + len(history)
            return counts
        for raw in baseline:
            row = clean(raw)
            patient = PatientRecord(
                member_key=row["member_key"], gender=row["gender"], age=row["age"], sbp=row["SBP"], bmi=row["BMI"],
                hb=row["Hb"], alb=row["Alb"], cr=row["Cr"], upcr=row["UPCR"], hypertension=row["hypertension"],
                prevalence_cvd=row["prevalence of CVD"], diabetes=row["diabetes"], use_raasi=row["use of RAASi"],
                use_ccb=row["use of CCB"], use_diuretics=row["use of diuretics"], urinary_occult_blood=row["urinary occult blood"],
            )
            session.add(patient)
            counts["inserted"] += 1
        session.flush()
        for raw in history:
            row = clean(raw)
            session.add(PatientHistoryRecord(member_key=row["member_key"], visit_month=row["visit_month"], egfr=row["egfr"], equation_evidence=row["equation_evidence"]))
            counts["inserted"] += 1
    return counts


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--execute", action="store_true", help="Confirm this explicit database import")
    args = parser.parse_args()
    if not args.execute:
        parser.error("Import not run. Pass --execute to explicitly import the two clinical CSV files.")
    require_database_url()
    if engine is None:
        raise RuntimeError("Database engine unavailable")
    from sqlalchemy.orm import Session as SASession
    with SASession(engine) as session:
        print(run_import(session))


if __name__ == "__main__":
    main()
