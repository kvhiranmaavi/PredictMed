"""Structured, source-aware reporting for human review."""

from app.schemas.agents import (
    CareCoordinationOutput,
    ClinicalInformationSupportOutput,
    ExplanationReport,
    PatientDataAnalysisOutput,
)


class ExplanationReportingAgent:
    def explain(
        self,
        patient_id: str,
        analysis: PatientDataAnalysisOutput | None,
        clinical_support: ClinicalInformationSupportOutput | None,
        care_coordination: CareCoordinationOutput | None,
        risk_status: str,
    ) -> ExplanationReport:
        if analysis is None:
            return ExplanationReport(
                patient_id=patient_id,
                observed_information=[],
                generated_summaries=[],
                research_model_output="No patient analysis was available; no risk result is attached.",
                missing_information=["patient_data_analysis_output"],
                uncertainty_and_limitations=["Upstream patient analysis did not complete."],
                feature_explanation="No verified feature-attribution evidence was supplied.",
            )

        data = PatientDataAnalysisOutput.model_validate(analysis)
        support = (
            ClinicalInformationSupportOutput.model_validate(clinical_support)
            if clinical_support is not None else None
        )
        care = (
            CareCoordinationOutput.model_validate(care_coordination)
            if care_coordination is not None else None
        )
        observed = [
            f"Present baseline fields: {', '.join(field.name for field in data.available_fields)} "
            f"(source: PatientService:clinical/baseline.csv; no field-level dates)."
        ]
        observed.extend(
            f"Recorded eGFR {item.value:g} at nominal visit month {item.nominal_visit_month} "
            f"(source: {item.source}; provenance: {item.provenance or 'not recorded'}; date: unavailable)."
            for item in data.observations
        )
        generated = []
        if support is not None:
            generated.extend(finding.summary for finding in support.findings)
        if care is not None:
            generated.extend(suggestion.summary for suggestion in care.suggestions)
        if not generated:
            generated.append("No downstream component summary was available.")

        model_summary = (
            "Skipped: live clinical inference is unavailable. Synthetic B000-B011 model results "
            "are isolated from patient-service records."
            if risk_status == "skipped" else
            "No model result was supplied to this patient report."
        )
        missing = list(data.missing_fields)
        if data.inconsistent_fields:
            missing.append("Resolve the structural data consistency issues listed by patient_data_analysis.")
        if support is None:
            missing.append("clinical_information_support_output")
        if care is None:
            missing.append("care_coordination_output")
        limitations = list(data.limitations)
        if support is not None:
            limitations.extend(support.limitations)
        if care is not None:
            limitations.append("Care coordination entries are proposals only; none were completed or persisted.")
        return ExplanationReport(
            patient_id=data.patient_id,
            observed_information=observed,
            generated_summaries=generated,
            research_model_output=model_summary,
            missing_information=missing,
            uncertainty_and_limitations=list(dict.fromkeys(limitations)),
            feature_explanation="No verified SHAP or feature-attribution evidence was supplied; no feature contribution is reported.",
        )
