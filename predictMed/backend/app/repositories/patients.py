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
