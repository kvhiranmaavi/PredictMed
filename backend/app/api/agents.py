
"""Research-only orchestration endpoint for the deterministic agent modules."""

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.auth import require_roles
from app.db import get_db
from app.db.models import UserAccount
from app.schemas.agents import (
    AuditEventRecord,
    OrchestrationRunRecord,
    PersistedAgentExecutionRecord,
    PatientAgentOrchestrationRequest,
    PatientAgentOrchestrationResponse,
    ResearchAgentReplayResponse,
)
from app.services.agent_orchestrator import AgentOrchestratorError, ResearchAgentOrchestrator
from app.services.general_agent_orchestrator import GeneralAgentOrchestrator
from app.services.orchestration_persistence import OrchestrationPersistence, OrchestrationPersistenceError
from app.services.patient_service import PatientService
from app.agents.patient_data_analysis import PatientNotFoundError
from app.services.research_prediction import ResearchPredictionService

logger = logging.getLogger("predictmed.api.agents")
router = APIRouter(prefix="/agents", tags=["research agents"])


@router.get(
    "/research/replay",
    response_model=ResearchAgentReplayResponse,
    summary="Run the coordinated synthetic research agent replay",
    description=(
        "Runs deterministic clinical reasoning and care prioritization over the verified "
        "B000-B011 research fixtures. Results are drafts requiring human approval. "
        "This route does not process database patients or perform clinical actions."
    ),
)
def research_agent_replay(
    request: Request,
    review_minutes: int = Query(20, ge=1, le=240),
    _user: UserAccount = Depends(require_roles("admin", "doctor")),
) -> ResearchAgentReplayResponse:
    prediction_service: ResearchPredictionService | None = getattr(
        request.app.state, "research_prediction_service", None
    )
    if prediction_service is None or not prediction_service.ready:
        raise HTTPException(503, "Research agent replay is unavailable")
    try:
        result = ResearchAgentOrchestrator(prediction_service).run_research_replay(review_minutes)
    except AgentOrchestratorError as exc:
        logger.exception("Research agent replay failed")
        raise HTTPException(503, "Research agent replay requires verified synthetic assignment and capacity fixtures.") from exc
    return ResearchAgentReplayResponse(**result)


@router.post(
    "/patients/{patient_id}/analysis",
    response_model=PatientAgentOrchestrationResponse,
    summary="Run authorized research-dataset patient analysis",
    description=(
        "Runs selected deterministic analysis components against a record returned by the "
        "existing PatientService. Admin or doctor access is required. Live clinical risk "
        "inference is unavailable; synthetic fixture scores are never attached to patient records."
    ),
)
def analyze_patient(
    payload: PatientAgentOrchestrationRequest,
    patient_id: Annotated[str, Path(min_length=1, max_length=64)],
    _user: UserAccount = Depends(require_roles("admin", "doctor")),
    db: Session = Depends(get_db),
) -> PatientAgentOrchestrationResponse:
    try:
        patient_service = PatientService(session=db)
        return GeneralAgentOrchestrator(patient_service).run(
            patient_id, payload.components, _user.username, db
        )
    except PatientNotFoundError as exc:
        raise HTTPException(404, "Patient record not found") from exc
    except OrchestrationPersistenceError as exc:
        logger.error("Orchestration persistence failed error_type=%s", type(exc).__name__)
        raise HTTPException(503, "Orchestration persistence is unavailable") from exc
    except (FileNotFoundError, ValueError, RuntimeError) as exc:
        logger.error("Patient agent input unavailable error_type=%s", type(exc).__name__)
        raise HTTPException(503, "Patient analysis is unavailable") from exc


def _require_accessible_run(run_id: str, user: UserAccount, db: Session):
    run = OrchestrationPersistence.get_authorized_run(db, run_id, user.username, user.role)
    if run is None:
        raise HTTPException(404, "Orchestration run not found")
    return run


def _read_error(exc: SQLAlchemyError) -> HTTPException:
    logger.error("Orchestration record retrieval failed error_type=%s", type(exc).__name__)
    return HTTPException(503, "Orchestration records are unavailable")


@router.get("/runs", response_model=list[OrchestrationRunRecord], summary="List authorized orchestration runs")
def list_orchestration_runs(
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    user: UserAccount = Depends(require_roles("admin", "doctor")),
    db: Session = Depends(get_db),
) -> list[OrchestrationRunRecord]:
    try:
        runs = OrchestrationPersistence.list_runs(db, user.username, user.role, offset, limit)
        return [OrchestrationRunRecord.model_validate(run, from_attributes=True) for run in runs]
    except SQLAlchemyError as exc:
        raise _read_error(exc) from exc


@router.get("/runs/{run_id}", response_model=OrchestrationRunRecord, summary="Get an authorized orchestration run")
def get_orchestration_run(
    run_id: str,
    user: UserAccount = Depends(require_roles("admin", "doctor")),
    db: Session = Depends(get_db),
) -> OrchestrationRunRecord:
    try:
        run = _require_accessible_run(run_id, user, db)
        return OrchestrationRunRecord.model_validate(run, from_attributes=True)
    except SQLAlchemyError as exc:
        raise _read_error(exc) from exc


@router.get(
    "/runs/{run_id}/executions",
    response_model=list[PersistedAgentExecutionRecord],
    summary="Get authorized component execution records",
)
def get_orchestration_executions(
    run_id: str,
    user: UserAccount = Depends(require_roles("admin", "doctor")),
    db: Session = Depends(get_db),
) -> list[PersistedAgentExecutionRecord]:
    try:
        _require_accessible_run(run_id, user, db)
        records = OrchestrationPersistence.list_executions(db, run_id)
        return [PersistedAgentExecutionRecord.model_validate(record, from_attributes=True) for record in records]
    except SQLAlchemyError as exc:
        raise _read_error(exc) from exc


@router.get(
    "/runs/{run_id}/audit",
    response_model=list[AuditEventRecord],
    summary="Get authorized orchestration audit events",
)
def get_orchestration_audit(
    run_id: str,
    user: UserAccount = Depends(require_roles("admin", "doctor")),
    db: Session = Depends(get_db),
) -> list[AuditEventRecord]:
    try:
        _require_accessible_run(run_id, user, db)
        events = OrchestrationPersistence.list_audit_events(db, run_id)
        return [AuditEventRecord.model_validate(event, from_attributes=True) for event in events]
    except SQLAlchemyError as exc:
        raise _read_error(exc) from exc
