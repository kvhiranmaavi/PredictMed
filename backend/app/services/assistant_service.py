"""Deterministic, source-grounded answers for the PredictMed Virtual Agent."""

from app.agents.patient_data_analysis import PatientDataAnalysisAgent, PatientNotFoundError
from app.db.models import UserAccount
from app.schemas.agents import AgentName
from app.schemas.assistant import AssistantChatRequest, AssistantChatResponse
from app.services.general_agent_orchestrator import GeneralAgentOrchestrator
from app.services.orchestration_persistence import OrchestrationPersistence
from app.services.patient_service import PatientService, database_patient_repository
from sqlalchemy.orm import Session


class AssistantContextNotFound(LookupError):
    """The requested patient or run is not visible to the authenticated user."""


class GroundedAssistantService:
    """Answer from fixed education text and explicitly authorized backend data."""

    LIMITATIONS = [
        "This Virtual Agent uses deterministic knowledge rules, not an LLM.",
        "It does not diagnose, prescribe, or provide predictions; no prediction is clinically validated.",
        "The current patient dataset is a research cohort, not a live EHR feed.",
    ]

    COMPONENTS = (
        "Patient Data Analysis checks available fields, missing values, data quality, and source provenance.",
        "CKD Risk Analysis is unavailable for clinical patient records; synthetic B000-B011 scores are separate research fixtures.",
        "Clinical Information Support summarizes evidence and review flags without diagnosing or prescribing.",
        "Care Coordination returns proposals for human review; it does not complete care actions or change assignments.",
        "Explanation and Reporting separates observations from generated summaries; verified SHAP explanations are unavailable.",
    )
    ALL_COMPONENTS: list[AgentName] = [
        "patient_data_analysis",
        "ckd_risk_analysis",
        "clinical_information_support",
        "care_coordination",
        "explanation_reporting",
    ]

    def __init__(self, patient_service: PatientService | None = None) -> None:
        self.patient_service = patient_service

    @staticmethod
    def _response(reply: str, scope: str, sources: list[str]) -> AssistantChatResponse:
        return AssistantChatResponse(
            reply=reply,
            scope=scope,
            sources=sources,
            limitations=list(GroundedAssistantService.LIMITATIONS),
        )

    def answer(
        self,
        request: AssistantChatRequest,
        user: UserAccount,
        session: Session,
    ) -> AssistantChatResponse:
        question = request.message.casefold()
        if request.patient_id:
            if user.role not in {"admin", "doctor"}:
                raise PermissionError("Patient context is not available for this role")
            try:
                repository = database_patient_repository(session) if self.patient_service is None else None
                patient_service = self.patient_service or (PatientService(repository=repository) if repository is not None else PatientService())
                if self._requests_full_analysis(question):
                    result = GeneralAgentOrchestrator(patient_service).run(
                        request.patient_id,
                        self.ALL_COMPONENTS,
                        user.username,
                        session,
                    )
                    return self._answer_orchestration(result)
                analysis = PatientDataAnalysisAgent(patient_service).analyze(request.patient_id)
            except PatientNotFoundError as exc:
                raise AssistantContextNotFound("Patient record not found") from exc
            return self._answer_patient(question, analysis)

        if request.run_id:
            if user.role not in {"admin", "doctor"}:
                raise PermissionError("Run context is not available for this role")
            run = OrchestrationPersistence.get_authorized_run(
                session, request.run_id, user.username, user.role
            )
            if run is None:
                raise AssistantContextNotFound("Orchestration run not found")
            executions = OrchestrationPersistence.list_executions(session, request.run_id)
            audit = OrchestrationPersistence.list_audit_events(session, request.run_id)
            return self._answer_run(run, executions, audit)

        return self._answer_education(question)

    @staticmethod
    def _requests_full_analysis(question: str) -> bool:
        normalized = " ".join(question.casefold().strip().split())
        return normalized in {
            "run the five-component research analysis",
            "run five-component research analysis",
            "run the five agent analysis",
            "run five agent analysis",
        }

    def _answer_orchestration(self, result) -> AssistantChatResponse:
        component_lines = []
        for execution in result.executions:
            line = f"{execution.agent}: {execution.status}"
            if execution.reason:
                line += f" ({execution.reason})"
            if execution.agent == "patient_data_analysis" and execution.output:
                line += (
                    f"; {len(execution.output.get('available_fields', []))} available fields, "
                    f"{len(execution.output.get('missing_fields', []))} missing fields, "
                    f"{len(execution.output.get('observations', []))} observations"
                )
            elif execution.agent == "care_coordination" and execution.output:
                suggestions = execution.output.get("suggestions", [])
                line += f"; {len(suggestions)} proposals, none completed"
            component_lines.append(line)
        reply = (
            f"The five-component research analysis completed with run ID {result.run_id} and status {result.status}. "
            f"Component results: {' | '.join(component_lines)}. "
            "No clinical CKD prediction, diagnosis, prescription, or care action was produced. "
            "Any care items are proposals requiring human review."
        )
        return AssistantChatResponse(
            reply=reply,
            scope="run",
            sources=["GeneralAgentOrchestrator", "PatientService", "OrchestrationPersistence"],
            limitations=list(self.LIMITATIONS),
            run_id=result.run_id,
        )

    def _answer_patient(self, question: str, analysis) -> AssistantChatResponse:
        if any(word in question for word in ("risk", "predict", "probability", "progression", "score")):
            reply = (
                f"No clinical CKD prediction is available for patient {analysis.patient_id}. "
                "The patient analysis endpoint does not attach synthetic B000-B011 research scores to patient records."
            )
            return self._response(reply, "patient", ["PatientDataAnalysisAgent", "CKDRiskAnalysisAgent"])

        if any(word in question for word in ("missing", "incomplete", "gap", "outdated", "test")):
            missing = ", ".join(analysis.missing_fields) if analysis.missing_fields else "No missing baseline fields were reported."
            issues = sorted({item.code for item in analysis.inconsistent_fields})
            issue_text = ", ".join(issues) if issues else "No structural data-quality issue codes were reported."
            reply = (
                f"Patient {analysis.patient_id}: missing baseline fields: {missing}. "
                f"Data-quality issue codes: {issue_text} Calendar dates and test freshness cannot be assessed from the available dataset."
            )
            return self._response(reply, "patient", ["PatientService:research cohort", "PatientDataAnalysisAgent"])

        if any(word in question for word in ("provenance", "source", "where", "equation")):
            observation_sources = sorted({
                f"{item.source} (equation evidence: {item.provenance or 'unavailable'})"
                for item in analysis.observations
            })
            provenance = "; ".join(observation_sources) if observation_sources else "No valid history observations were returned."
            reply = (
                f"The record was read through PatientService from the project research dataset. "
                f"eGFR history source and provenance: {provenance}. Baseline rows do not contain record-level measurement provenance, "
                "and calendar observation dates are unavailable."
            )
            return self._response(reply, "patient", ["PatientService", "PatientDataAnalysisAgent"])

        if any(word in question for word in ("history", "trend", "summar", "observation", "record", "patient")):
            observed = "; ".join(
                f"month {item.nominal_visit_month}: eGFR {item.value:g} (source {item.source}; provenance {item.provenance or 'unavailable'})"
                for item in analysis.observations
            ) or "No valid eGFR history observations were returned."
            available = ", ".join(item.name for item in analysis.available_fields) or "none"
            reply = (
                f"Patient {analysis.patient_id} data review (project research dataset): available baseline fields: {available}. "
                f"Recorded eGFR observations: {observed}. Nominal visit months are not calendar dates; no slope or clinical prediction was calculated."
            )
            return self._response(reply, "patient", ["PatientService", "PatientDataAnalysisAgent"])

        return self._response(
            "I can summarize recorded observations, list missing fields, explain available provenance, or clarify that no clinical CKD prediction is available. The record was loaded by the backend for this authenticated request.",
            "patient",
            ["PatientDataAnalysisAgent"],
        )

    def _answer_run(self, run, executions, audit) -> AssistantChatResponse:
        component_lines = [
            f"{item.component_name}: {item.status}"
            + (f" ({item.duration_ms:.1f} ms)" if item.duration_ms is not None else "")
            + (f"; reason: {item.error_summary}" if item.error_summary else "")
            + (f"; persisted summary: {item.output_summary}" if item.output_summary else "")
            for item in executions
        ] or ["No component execution records were returned."]
        event_lines = [f"{item.event_type}: {item.outcome}" for item in audit]
        reply = (
            f"Run {run.run_id}: status {run.status}; task {run.task_type}; "
            f"requested components: {', '.join(run.requested_components)}. "
            f"Component records: {' | '.join(component_lines)}. "
            f"Audit events: {' | '.join(event_lines) if event_lines else 'none recorded'}. "
            "Persisted component output is intentionally minimized and does not contain the original patient observations or full report."
        )
        return self._response(reply, "run", ["OrchestrationPersistence", "AgentExecution", "AuditEvent"])

    def _answer_education(self, question: str) -> AssistantChatResponse:
        if any(word in question for word in ("five", "component", "agent", "orchestrat")):
            return self._response(
                "PredictMed's five orchestration components:\n" + "\n".join(self.COMPONENTS),
                "education",
                ["PredictMed agent architecture"],
            )
        if any(word in question for word in ("research", "synthetic", "clinical validation", "validated")):
            return self._response(
                "B000-B011 are synthetic research fixtures. Their predictions are not patient-record predictions, do not establish clinical validation, and must not be used as clinical advice. The current patient dataset also lacks cutoff-aware dated observations and provenance required for live clinical inference.",
                "education",
                ["ML_RESEARCH.md", "PredictMed research limitations"],
            )
        if any(word in question for word in ("predictmed", "workspace", "run history", "audit", "status", "function")):
            return self._response(
                "PredictMed provides an authenticated role-aware workspace, deterministic research analysis components, and persistent operational run/execution/audit records. Doctors can inspect their own orchestration runs; admins can inspect runs under the existing admin policy. Analyst access is aggregate-only. Persisted summaries are minimized.",
                "education",
                ["PredictMed workspace API", "PredictMed agents API"],
            )
        if any(word in question for word in ("diagnos", "prescrib", "medication", "treatment", "drug", "dose")):
            return self._response(
                "I cannot diagnose, prescribe, or recommend medication changes. A treating clinician must make those decisions using the complete clinical record.",
                "education",
                ["Virtual Agent safety policy"],
            )
        if any(word in question for word in ("egfr", "uacr", "albumin", "ckd", "kidney")):
            return self._response(
                "CKD is defined by abnormalities of kidney structure or function present for more than three months. eGFR and urine albumin-to-creatinine ratio (uACR) are commonly used in assessment. A single eGFR value alone does not establish CKD. This is general education, not an individual diagnosis or treatment recommendation.",
                "education",
                ["KDIGO CKD terminology used by PredictMed education content"],
            )
        return self._response(
            "I can explain CKD terms, PredictMed's five orchestration components, research-only limitations, or—when you select an authorized patient or run—summarize backend-loaded observations or persisted run status.",
            "education",
            ["PredictMed Virtual Agent knowledge rules"],
        )
