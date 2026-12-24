from app.repositories.patients import CsvPatientRepository, DatabasePatientRepository, PatientRepository


def database_patient_repository(session):
    """Prefer an explicitly imported research cohort; never merge it with CSV rows."""
    if session is None:
        return None
    repository = DatabasePatientRepository(session)
    return repository if repository.counts()[0] else None


class PatientService:
    def __init__(self, repository: PatientRepository | None = None, session=None) -> None:
        self.repository = repository or database_patient_repository(session) or CsvPatientRepository()

    def list_patients(self, offset: int, limit: int, gender: int | None = None) -> list[dict]:
        return self.repository.list_patients(offset, limit, gender)

    def get_patient(self, patient_id: str) -> dict | None:
        return self.repository.get_patient(patient_id)

    def get_history(self, patient_id: str) -> list[dict]:
        return self.repository.get_history(patient_id)

    def search(self, query: str, limit: int) -> list[dict]:
        return self.repository.search(query, limit)
