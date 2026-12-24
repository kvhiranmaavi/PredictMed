"""Validated summaries over records returned by the existing PatientService."""

from math import isfinite
from numbers import Integral, Real

from app.schemas.agents import (
    AnalyzedField,
    ClinicalObservation,
    DataQualityIssue,
    PatientDataAnalysisOutput,
)
from app.services.patient_service import PatientService

BASELINE_FIELDS = (
    "gender", "age", "SBP", "BMI", "Hb", "Alb", "Cr", "UPCR",
    "hypertension", "prevalence of CVD", "diabetes", "use of RAASi",
    "use of CCB", "use of diuretics", "urinary occult blood",
)
NUMERIC_FIELDS = {
    "age", "SBP", "BMI", "Hb", "Alb", "Cr", "UPCR", "urinary occult blood",
}
FLAG_FIELDS = {"hypertension", "prevalence of CVD", "diabetes", "use of RAASi", "use of CCB", "use of diuretics"}
BASELINE_SOURCE = "PatientService:clinical/baseline.csv"
HISTORY_SOURCE = "PatientService:clinical/history.csv"


class PatientNotFoundError(LookupError):
    pass


class PatientDataAnalysisAgent:
    """Read only through PatientService; do not open user-selected files or SQL."""

    def __init__(self, patient_service: PatientService) -> None:
        self.patient_service = patient_service

    @staticmethod
    def _number(value: object) -> float | None:
        if isinstance(value, bool) or not isinstance(value, Real):
            return None
        result = float(value)
        return result if isfinite(result) else None

    def analyze(self, patient_id: str) -> PatientDataAnalysisOutput:
        record = self.patient_service.get_patient(patient_id)
        if record is None:
            raise PatientNotFoundError("Patient record not found")
        if record.get("member_key") != patient_id:
            raise ValueError("Patient service returned a mismatched identifier")
        history = self.patient_service.get_history(patient_id)
        issues: list[DataQualityIssue] = []
        available: list[AnalyzedField] = []
        missing: list[str] = []

        for name in BASELINE_FIELDS:
            value = record.get(name)
            if value is None or value == "":
                missing.append(name)
                continue
            if name in NUMERIC_FIELDS:
                numeric = self._number(value)
                if numeric is None:
                    issues.append(DataQualityIssue(
                        source=f"{BASELINE_SOURCE}:{name}",
                        code="invalid_numeric_value",
                        message="Value is not a finite numeric observation.",
                    ))
                    continue
                if numeric < 0 or (name == "Cr" and numeric <= 0):
                    issues.append(DataQualityIssue(
                        source=f"{BASELINE_SOURCE}:{name}",
                        code="invalid_nonpositive_or_negative_value",
                        message="Value violates the nonnegative data-integrity check.",
                    ))
                    continue
                clean_value: int | float = int(numeric) if name == "age" and numeric.is_integer() else numeric
                if name == "age" and not numeric.is_integer():
                    issues.append(DataQualityIssue(
                        source=f"{BASELINE_SOURCE}:{name}",
                        code="nonintegral_age",
                        message="Age is not stored as a whole number.",
                    ))
                    continue
            elif isinstance(value, Integral) and not isinstance(value, bool):
                clean_value = int(value)
            else:
                issues.append(DataQualityIssue(
                    source=f"{BASELINE_SOURCE}:{name}",
                    code="invalid_categorical_value",
                    message="Expected a coded integer value.",
                ))
                continue

            if name == "gender" and clean_value not in (1, 2):
                issues.append(DataQualityIssue(
                    source=f"{BASELINE_SOURCE}:{name}",
                    code="unsupported_gender_code",
                    message="Value is outside the dataset's documented code set.",
                ))
                continue
            if name in FLAG_FIELDS and clean_value not in (0, 1):
                issues.append(DataQualityIssue(
                    source=f"{BASELINE_SOURCE}:{name}",
                    code="unsupported_flag_code",
                    message="Value is outside the dataset's documented 0/1 code set.",
                ))
                continue
            available.append(AnalyzedField(
                name=name,
                value=clean_value,
                source=BASELINE_SOURCE,
                observed_on=None,
                provenance=None,
            ))

        observations: list[ClinicalObservation] = []
        seen_months: set[int] = set()
        for row in history:
            if row.get("member_key") != patient_id:
                issues.append(DataQualityIssue(
                    source=HISTORY_SOURCE,
                    code="patient_key_mismatch",
                    message="History row does not match the requested patient identifier.",
                ))
                continue
            month_value = row.get("visit_month")
            if isinstance(month_value, bool) or not isinstance(month_value, (Integral, Real)):
                issues.append(DataQualityIssue(
                    source=HISTORY_SOURCE,
                    code="invalid_visit_month",
                    message="Visit month is missing or not numeric.",
                ))
                continue
            month_number = float(month_value)
            if not isfinite(month_number) or not month_number.is_integer() or month_number < 0:
                issues.append(DataQualityIssue(
                    source=HISTORY_SOURCE,
                    code="invalid_visit_month",
                    message="Visit month is not a nonnegative whole number.",
                ))
                continue
            visit_month = int(month_number)
            if visit_month in seen_months:
                issues.append(DataQualityIssue(
                    source=f"{HISTORY_SOURCE}:visit_month={visit_month}",
                    code="duplicate_visit_month",
                    message="More than one history row is present for this nominal visit month.",
                ))
                continue
            egfr = self._number(row.get("egfr"))
            if egfr is None or egfr <= 0:
                issues.append(DataQualityIssue(
                    source=f"{HISTORY_SOURCE}:visit_month={visit_month}:egfr",
                    code="invalid_egfr_value",
                    message="eGFR is not a finite positive numeric observation.",
                ))
                continue
            evidence = row.get("equation_evidence")
            if not isinstance(evidence, str) or not evidence.strip():
                issues.append(DataQualityIssue(
                    source=f"{HISTORY_SOURCE}:visit_month={visit_month}:equation_evidence",
                    code="missing_equation_provenance",
                    message="Equation provenance is unavailable.",
                ))
            seen_months.add(visit_month)
            observations.append(ClinicalObservation(
                metric="eGFR",
                value=egfr,
                nominal_visit_month=visit_month,
                observed_on=None,
                source=HISTORY_SOURCE,
                provenance=evidence if isinstance(evidence, str) and evidence.strip() else None,
            ))

        limitations = [
            "PatientService currently reads the project's restricted research cohort dataset, not a live EHR feed.",
            "Calendar observation dates and availability timestamps are not present; nominal visit months are preserved without converting them to dates.",
            "Baseline rows do not contain record-level measurement provenance.",
            "This component performs structural data checks only and does not establish clinical validity.",
        ]
        return PatientDataAnalysisOutput(
            patient_id=patient_id,
            data_scope="project_research_dataset",
            available_fields=available,
            missing_fields=missing,
            inconsistent_fields=issues,
            observations=sorted(observations, key=lambda item: item.nominal_visit_month),
            limitations=limitations,
        )
