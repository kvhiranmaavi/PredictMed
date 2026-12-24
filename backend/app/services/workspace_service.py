"""Role-aware read-only workspace projection over existing clinical CSV services."""

from app.services.dataset_service import DatasetServiceError, get_dataset_summary
from app.services.patient_service import PatientService, database_patient_repository


class WorkspaceServiceError(RuntimeError):
    pass


def build_workspace(username: str, role: str, session=None) -> dict:
    if role not in {"admin", "doctor", "nurse", "analyst"}:
        raise PermissionError("Unsupported workspace role")

    repository = database_patient_repository(session)
    try:
        if repository is not None:
            baseline_count, history_count = repository.counts()
        else:
            summary = get_dataset_summary()
            counts = {item["name"]: item["record_count"] for item in summary["files"]}
            baseline_count = counts.get("clinical/baseline.csv", 0)
            history_count = counts.get("clinical/history.csv", 0)
        cohort_status = "available"
    except DatasetServiceError:
        # The private research cohort is optional for authenticated operational workflows.
        baseline_count = history_count = None
        cohort_status = "unavailable"
    result = {
        "mode": "backend_read_only",
        "user": {"username": username, "role": role},
        "coverage": {
            "baseline_patients": baseline_count,
            "history_observations": history_count,
            "clinical_predictions_available": 0,
        },
        "research_cohort_status": cohort_status,
        "individual_records_available": cohort_status == "available" and role in {"admin", "doctor"},
        "members": [],
        "unavailable_workflows": [
            "laboratory_imports",
            "corrections",
            "clinical_actions",
            "nurse_assignments",
            "capacity_management",
            "audit_history",
        ],
    }
    if role in {"analyst", "nurse"} or cohort_status == "unavailable":
        return result

    try:
        patients = PatientService(repository=repository)
        records = []
        for offset in range(0, baseline_count, 200):
            records.extend(patients.list_patients(offset, min(200, baseline_count - offset)))
        members = []
        baseline_names = {
            "gender", "age", "SBP", "BMI", "Hb", "Alb", "Cr", "UPCR",
            "hypertension", "prevalence of CVD", "diabetes", "use of RAASi",
            "use of CCB", "use of diuretics", "urinary occult blood",
        }
        for record in records:
            member_key = str(record["member_key"])
            history = patients.get_history(member_key)
            members.append(
                {
                    "member_key": member_key,
                    "gender": int(record["gender"]),
                    "age": int(record["age"]),
                    "baseline": {key: record.get(key) for key in baseline_names},
                    "history": [
                        {
                            "visit_month": int(item["visit_month"]),
                            "egfr": float(item["egfr"]),
                            "equation_evidence": str(item["equation_evidence"]),
                        }
                        for item in history
                    ],
                    "risk_12m": None,
                    "prediction_status": "No eligible clinical prediction available.",
                }
            )
        result["members"] = members
    except (FileNotFoundError, ValueError, KeyError, TypeError):
        # Do not treat an invalid cohort as an empty or valid dataset.
        result["research_cohort_status"] = "unavailable"
        result["individual_records_available"] = False
        result["coverage"]["baseline_patients"] = None
        result["coverage"]["history_observations"] = None
        result["members"] = []
    return result
