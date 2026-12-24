from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

AgentName = Literal[
    "patient_data_analysis",
    "ckd_risk_analysis",
    "clinical_information_support",
    "care_coordination",
    "explanation_reporting",
]


class ResearchAgentReplayResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    research_only: Literal[True]
    synthetic_only: Literal[True]
    not_clinically_validated: Literal[True]
    automatic_actions_taken: Literal[False]
    work_date: date
    agents: list[str]
    summaries: list[dict[str, Any]]
    queue: dict[str, Any]
    limitations: list[str]


class PatientAgentOrchestrationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    components: list[AgentName] = Field(default_factory=lambda: [
        "patient_data_analysis",
        "ckd_risk_analysis",
        "clinical_information_support",
        "care_coordination",
        "explanation_reporting",
    ], min_length=1)

    @field_validator("components")
    @classmethod
    def unique_components(cls, value: list[AgentName]) -> list[AgentName]:
        if len(value) != len(set(value)):
            raise ValueError("Agent components must not be repeated")
        return value


class DataQualityIssue(BaseModel):
    source: str
    code: str
    message: str


class AnalyzedField(BaseModel):
    name: str
    value: int | float | str | bool | None
    source: str
    observed_on: date | None = None
    provenance: str | None = None


class ClinicalObservation(BaseModel):
    metric: str
    value: float
    nominal_visit_month: int
    observed_on: date | None = None
    source: str
    provenance: str | None = None


class PatientDataAnalysisOutput(BaseModel):
    patient_id: str
    data_scope: Literal["project_research_dataset"]
    available_fields: list[AnalyzedField]
    missing_fields: list[str]
    inconsistent_fields: list[DataQualityIssue]
    observations: list[ClinicalObservation]
    limitations: list[str]


class CKDRiskAnalysisOutput(BaseModel):
    patient_id: str
    status: Literal["unavailable_for_clinical_patient"]
    risk_12m: None = None
    research_only: Literal[True] = True
    reason: str


class SupportFinding(BaseModel):
    code: str
    summary: str
    sources: list[str]
    clinician_review_required: bool


class ClinicalInformationSupportOutput(BaseModel):
    patient_id: str
    findings: list[SupportFinding]
    review_flags: list[str]
    limitations: list[str]
    diagnosis_or_treatment_provided: Literal[False] = False


class CareSuggestion(BaseModel):
    kind: str
    review_priority: Literal["data_quality_review", "provenance_review", "record_review"]
    summary: str
    source_components: list[str]
    status: Literal["proposed"] = "proposed"
    requires_human_review: Literal[True] = True
    completed: Literal[False] = False


class CareCoordinationOutput(BaseModel):
    patient_id: str
    suggestions: list[CareSuggestion]
    assignments_changed: Literal[False] = False
    clinical_actions_taken: Literal[False] = False


class ExplanationReport(BaseModel):
    patient_id: str
    report_type: Literal["human_review_summary"] = "human_review_summary"
    observed_information: list[str]
    generated_summaries: list[str]
    research_model_output: str
    missing_information: list[str]
    uncertainty_and_limitations: list[str]
    feature_explanation: str
    clinical_claims_made: Literal[False] = False


class AgentExecutionResult(BaseModel):
    agent: AgentName
    status: Literal["success", "failed", "skipped"]
    duration_ms: float = 0
    reason: str | None = None
    output: dict[str, Any] | None = None


class PatientAgentOrchestrationResponse(BaseModel):
    run_id: str
    patient_id: str
    status: Literal["success", "partial", "failed"]
    research_only: Literal[True] = True
    clinical_prediction_available: Literal[False] = False
    executions: list[AgentExecutionResult]
    report: ExplanationReport | None = None


class SharedOrchestrationState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str
    patient_id: str
    requested_components: list[AgentName]
    patient_analysis: PatientDataAnalysisOutput | None = None
    clinical_support: ClinicalInformationSupportOutput | None = None
    care_coordination: CareCoordinationOutput | None = None
    executions: list[AgentExecutionResult] = Field(default_factory=list)


class OrchestrationRunRecord(BaseModel):
    run_id: str
    requesting_user: str
    task_type: str
    status: Literal["running", "completed", "partial", "failed"]
    requested_components: list[str]
    started_at: datetime
    completed_at: datetime | None = None
    duration_ms: float | None = None
    error_summary: str | None = None
    created_at: datetime
    updated_at: datetime


class PersistedAgentExecutionRecord(BaseModel):
    execution_id: str
    run_id: str
    component_name: str
    status: Literal["running", "success", "failed", "skipped"]
    started_at: datetime | None = None
    completed_at: datetime | None = None
    duration_ms: float
    output_summary: dict[str, Any] | None = None
    error_summary: str | None = None


class AuditEventRecord(BaseModel):
    event_id: str
    actor: str
    run_id: str | None = None
    event_type: str
    event_at: datetime
    event_metadata: dict[str, Any]
    outcome: str
