from typing import Protocol

import pandas as pd

from app.core.config import DATASET_DIR


class PatientRepository(Protocol):
    def list_patients(self, offset: int, limit: int, gender: int | None = None) -> list[dict]: ...
    def get_patient(self, patient_id: str) -> dict | None: ...
    def get_history(self, patient_id: str) -> list[dict]: ...
    def search(self, query: str, limit: int) -> list[dict]: ...


class CsvPatientRepository:
    def __init__(self, dataset_dir=DATASET_DIR) -> None:
        baseline_path = dataset_dir / "clinical" / "baseline.csv"
        history_path = dataset_dir / "clinical" / "history.csv"
        if not baseline_path.is_file() or not history_path.is_file():
            raise FileNotFoundError("Required clinical patient dataset files are unavailable")
        try:
            self.baseline = pd.read_csv(baseline_path).astype(object).where(lambda x: pd.notna(x), None)
            self.history = pd.read_csv(history_path).astype(object).where(lambda x: pd.notna(x), None)
        except (OSError, UnicodeError, pd.errors.ParserError, ValueError) as exc:
            raise ValueError("Clinical patient dataset files could not be read") from exc
        if "member_key" not in self.baseline or "member_key" not in self.history:
            raise ValueError("Clinical files are missing the member_key identifier")

    def list_patients(self, offset: int, limit: int, gender: int | None = None) -> list[dict]:
        frame = self.baseline
        if gender is not None:
            frame = frame[frame["gender"] == gender]
        return frame.iloc[offset : offset + limit].to_dict("records")

    def get_patient(self, patient_id: str) -> dict | None:
        rows = self.baseline[self.baseline.member_key == patient_id]
        return None if rows.empty else rows.iloc[0].to_dict()

    def get_history(self, patient_id: str) -> list[dict]:
        rows = self.history[self.history.member_key == patient_id].sort_values("visit_month")
        return rows.to_dict("records")

    def search(self, query: str, limit: int) -> list[dict]:
        rows = self.baseline[self.baseline.member_key.str.contains(query, case=False, regex=False)]
        return rows.head(limit).to_dict("records")


class DatabasePatientRepository:
    """Read the historical research cohort populated by import_clinical_csv.

    Never reads organization enrollment records or synthetic ML fixture data.
    """
    def __init__(self, session):
        self.session = session

    @staticmethod
    def _record(record):
        if record is None:
            return None
        return {
            prop.columns[0].name: getattr(record, prop.key)
            for prop in record.__mapper__.column_attrs
        }

    def counts(self):
        from sqlalchemy import func, select
        from app.db.models import PatientRecord, PatientHistoryRecord
        return (
            self.session.scalar(select(func.count()).select_from(PatientRecord)),
            self.session.scalar(select(func.count()).select_from(PatientHistoryRecord)),
        )

    def list_patients(self, offset, limit, gender=None):
        from sqlalchemy import select
        from app.db.models import PatientRecord
        query = select(PatientRecord).order_by(PatientRecord.member_key)
        if gender is not None:
            query = query.where(PatientRecord.gender == gender)
        return [self._record(row) for row in self.session.scalars(query.offset(offset).limit(limit))]

    def get_patient(self, patient_id):
        from app.db.models import PatientRecord
        return self._record(self.session.get(PatientRecord, patient_id))

    def get_history(self, patient_id):
        from sqlalchemy import select
        from app.db.models import PatientHistoryRecord
        query = select(PatientHistoryRecord).where(PatientHistoryRecord.member_key == patient_id).order_by(PatientHistoryRecord.visit_month)
        return [self._record(row) for row in self.session.scalars(query)]

    def search(self, query, limit):
        from sqlalchemy import select
        from app.db.models import PatientRecord
        statement = select(PatientRecord).where(PatientRecord.member_key.icontains(query, autoescape=True)).order_by(PatientRecord.member_key).limit(limit)
        return [self._record(row) for row in self.session.scalars(statement)]
