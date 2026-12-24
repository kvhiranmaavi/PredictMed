"""Typed, in-memory orchestration of authorized patient research analyses."""

import logging
from time import perf_counter
from uuid import uuid4

from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.agents.care_prioritization import coordinate_patient_review
from app.agents.ckd_risk_analysis import CKDRiskAnalysisAgent
from app.agents.clinical_reasoning import clinical_information_support
from app.agents.explanation_reporting import ExplanationReportingAgent
from app.agents.patient_data_analysis import PatientDataAnalysisAgent, PatientNotFoundError
from app.schemas.agents import (
    AgentExecutionResult,
    AgentName,
    PatientAgentOrchestrationResponse,
    PatientDataAnalysisOutput,
    SharedOrchestrationState,
)
from app.services.patient_service import PatientService
from app.services.orchestration_persistence import (
    OrchestrationPersistence,
    OrchestrationPersistenceError,
)

logger = logging.getLogger("predictmed.agent_orchestrator")
EXECUTION_ORDER: tuple[AgentName, ...] = (
    "patient_data_analysis",
    "ckd_risk_analysis",
    "clinical_information_support",
    "care_coordination",
    "explanation_reporting",
)


class GeneralAgentOrchestrator:
    """Run only selected components, passing Pydantic-validated outputs forward."""

    def __init__(self, patient_service: PatientService) -> None:
        self.patient_data_agent = PatientDataAnalysisAgent(patient_service)
        self.reporting_agent = ExplanationReportingAgent()
        self.risk_agent = CKDRiskAnalysisAgent(None)

    @staticmethod
    def _dump(output: BaseModel) -> dict:
        return output.model_dump(mode="json")

    @staticmethod
    def _execution(
        agent: AgentName,
        callback,
    ) -> tuple[AgentExecutionResult, BaseModel | None]:
        started = perf_counter()
        try:
            output = callback()
            if not isinstance(output, BaseModel):
                raise TypeError("Agent output did not satisfy its typed contract")
            validated = type(output).model_validate(output)
            return AgentExecutionResult(
                agent=agent,
                status="success",
                duration_ms=(perf_counter() - started) * 1000,
                output=GeneralAgentOrchestrator._dump(validated),
            ), validated
        except PatientNotFoundError:
            raise
        except Exception as exc:
            # Do not include patient values, IDs, source rows, or exception text in logs/results.
            logger.error("Agent component failed name=%s error_type=%s", agent, type(exc).__name__)
            return AgentExecutionResult(
                agent=agent,
                status="failed",
                duration_ms=(perf_counter() - started) * 1000,
                reason="component_failed",
            ), None

    @staticmethod
    def _skipped(agent: AgentName, reason: str) -> AgentExecutionResult:
        return AgentExecutionResult(agent=agent, status="skipped", reason=reason)

    def run(
        self,
        patient_id: str,
        requested_components: list[AgentName],
        requesting_user: str,
        session: Session,
    ) -> PatientAgentOrchestrationResponse:
        state = SharedOrchestrationState(
            run_id=str(uuid4()),
            patient_id=patient_id,
            requested_components=requested_components,
        )
        requested = set(requested_components)
        report = None
        risk_status = "not_requested"
        persistence = OrchestrationPersistence(session)
        run_started = perf_counter()

        def persist_result(execution: AgentExecutionResult) -> AgentExecutionResult:
            execution_id = persistence.start_execution(state.run_id, requesting_user, execution.agent)
            persistence.finish_execution(
                execution_id,
                state.run_id,
                requesting_user,
                execution.agent,
                execution.status,
                execution.duration_ms,
                execution.output,
                execution.reason,
            )
            return execution

        def execute_and_persist(agent: AgentName, callback):
            execution_id = persistence.start_execution(state.run_id, requesting_user, agent)
            try:
                execution, output = self._execution(agent, callback)
            except PatientNotFoundError:
                persistence.finish_execution(
                    execution_id, state.run_id, requesting_user, agent,
                    "failed", 0, None, "patient_not_found",
                )
                raise
            persistence.finish_execution(
                execution_id,
                state.run_id,
                requesting_user,
                agent,
                execution.status,
                execution.duration_ms,
                execution.output,
                execution.reason,
            )
            return execution, output

        try:
            persistence.create_run(state.run_id, requesting_user, requested_components)
            for agent in EXECUTION_ORDER:
                if agent not in requested:
                    state.executions.append(self._skipped(agent, "not_requested"))
                    continue

                if agent == "patient_data_analysis":
                    execution, output = execute_and_persist(
                        agent, lambda: self.patient_data_agent.analyze(patient_id)
                    )
                    if output is not None:
                        state.patient_analysis = PatientDataAnalysisOutput.model_validate(output)
                    state.executions.append(execution)
                    continue

                if agent == "ckd_risk_analysis":
                    output = self.risk_agent.for_patient(patient_id)
                    execution = AgentExecutionResult(
                        agent=agent,
                        status="skipped",
                        reason="live_clinical_inference_unavailable",
                        output=self._dump(output),
                    )
                    state.executions.append(persist_result(execution))
                    risk_status = execution.status
                    continue

                if agent == "clinical_information_support":
                    if state.patient_analysis is None:
                        skipped = self._skipped(agent, "patient_analysis_unavailable")
                        state.executions.append(persist_result(skipped))
                        continue
                    execution, output = execute_and_persist(
                        agent,
                        lambda: clinical_information_support(state.patient_analysis),
                    )
                    if output is not None:
                        state.clinical_support = output
                    state.executions.append(execution)
                    continue

                if agent == "care_coordination":
                    if state.patient_analysis is None or state.clinical_support is None:
                        skipped = self._skipped(agent, "required_upstream_output_unavailable")
                        state.executions.append(persist_result(skipped))
                        continue
                    execution, output = execute_and_persist(
                        agent,
                        lambda: coordinate_patient_review(state.patient_analysis, state.clinical_support),
                    )
                    if output is not None:
                        state.care_coordination = output
                    state.executions.append(execution)
                    continue

                if agent == "explanation_reporting":
                    execution, output = execute_and_persist(
                        agent,
                        lambda: self.reporting_agent.explain(
                            patient_id,
                            state.patient_analysis,
                            state.clinical_support,
                            state.care_coordination,
                            risk_status,
                        ),
                    )
                    if output is not None:
                        report = output
                    state.executions.append(execution)

            selected = [item for item in state.executions if item.agent in requested]
            if selected and all(item.status == "success" for item in selected):
                overall = "success"
            elif any(item.status == "success" for item in selected) or all(
                item.status == "skipped" for item in selected
            ):
                overall = "partial"
            else:
                overall = "failed"
            response = PatientAgentOrchestrationResponse(
                run_id=state.run_id,
                patient_id=patient_id,
                status=overall,
                executions=state.executions,
                report=report,
            )
            persistence.finish_run(
                state.run_id, requesting_user, overall, (perf_counter() - run_started) * 1000
            )
            return response
        except PatientNotFoundError:
            try:
                persistence.finish_run(
                    state.run_id, requesting_user, "failed", (perf_counter() - run_started) * 1000
                )
            except OrchestrationPersistenceError:
                persistence.fail_run_after_persistence_error(state.run_id, requesting_user)
            raise
        except OrchestrationPersistenceError:
            persistence.fail_run_after_persistence_error(state.run_id, requesting_user)
            raise
        except Exception as exc:
            persistence.fail_run_after_persistence_error(state.run_id, requesting_user)
            logger.error("Orchestration failed error_type=%s", type(exc).__name__)
            raise RuntimeError("Orchestration failed") from exc
