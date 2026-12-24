"""Opt-in, authenticated Stage C research endpoints. No model or clinical dispatch."""
import os

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.auth import require_roles
from app.db import get_db
from app.schemas.detection import AssessmentRequest
from app.services.canonical_store import CanonicalStoreError, STAGE_C_MANIFEST, SYN_ID
from app.services import detection_assessments as store

router = APIRouter(tags=["detection research"])


def research_reviewer(user=Depends(require_roles("doctor", "admin"))):
    if os.getenv("PREDICTMED_ENABLE_RESEARCH_DETECTION") != "1":
        raise HTTPException(503, "Synthetic research Detection API is disabled")
    allowed = {name.strip() for name in os.getenv("PREDICTMED_RESEARCH_REVIEWERS", "").split(",") if name.strip()}
    if user.username not in allowed:
        raise HTTPException(403, "Account is not enabled for synthetic research review")
    return user


def detection_service():
    # Do not break pre-existing backend routes if Detection is not installed.
    try:
        from agents.detection.integration import DetectionService
        return DetectionService(engine="langgraph")
    except (ImportError, OSError, ValueError, RuntimeError):
        raise HTTPException(503, "Detection service unavailable") from None


def check_member(member_key: str):
    if not SYN_ID.fullmatch(member_key):
        raise HTTPException(404, "Research patient not found")


def failure(exc):
    if isinstance(exc, KeyError):
        return HTTPException(404, "Research patient or assessment not found")
    if isinstance(exc, store.RequestConflict):
        return HTTPException(409, "Request ID already used with different inputs")
    if isinstance(exc, store.AssessmentRejected):
        return HTTPException(422, detail={"code": exc.code})
    return HTTPException(503, "Research assessment storage or service unavailable")


@router.get("/detection/patients", dependencies=[Depends(research_reviewer)])
def research_patients(offset: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=100),
                      db: Session = Depends(get_db)):
    try:
        return {"research_only": True, "manifest_sha256": STAGE_C_MANIFEST,
                "member_keys": store.list_member_keys(db, offset, limit)}
    except SQLAlchemyError as exc:
        raise failure(exc) from None


@router.post("/patients/{patient_id}/assess", status_code=201)
def assess(patient_id: str, body: AssessmentRequest, response: Response,
           user=Depends(research_reviewer), db: Session = Depends(get_db)):
    check_member(patient_id)
    try:
        result, created = store.run_assessment(db, detection_service(), patient_id, user.username, body)
    except (KeyError, CanonicalStoreError, store.RequestConflict,
            store.AssessmentRejected, SQLAlchemyError, RuntimeError) as exc:
        db.rollback()
        raise failure(exc) from None
    if not created:
        response.status_code = 200
    return result


@router.get("/patients/{patient_id}/assessment", dependencies=[Depends(research_reviewer)])
def latest(patient_id: str, db: Session = Depends(get_db)):
    check_member(patient_id)
    try:
        return store.latest_run(db, patient_id)
    except (KeyError, CanonicalStoreError, SQLAlchemyError, store.AssessmentRejected) as exc:
        raise failure(exc) from None


@router.get("/patients/{patient_id}/assessments", dependencies=[Depends(research_reviewer)])
def history(patient_id: str, offset: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
            db: Session = Depends(get_db)):
    check_member(patient_id)
    try:
        return {"research_only": True, "assessments": store.list_runs(db, patient_id, offset, limit)}
    except (KeyError, CanonicalStoreError, SQLAlchemyError, store.AssessmentRejected) as exc:
        raise failure(exc) from None


@router.get("/patients/{patient_id}/assessments/{run_id}", dependencies=[Depends(research_reviewer)])
def historical(patient_id: str, run_id: str, db: Session = Depends(get_db)):
    check_member(patient_id)
    try:
        return store.get_run(db, patient_id, run_id)
    except (KeyError, CanonicalStoreError, SQLAlchemyError, store.AssessmentRejected) as exc:
        raise failure(exc) from None


@router.get("/patients/{patient_id}/alerts", dependencies=[Depends(research_reviewer)])
def findings(patient_id: str, db: Session = Depends(get_db)):
    """Return persisted findings verbatim; do not create or execute clinical tasks."""
    check_member(patient_id)
    try:
        recorded = store.latest_run(db, patient_id)
        a = recorded["response"]["assessment"]
        return {"research_only": True, "execution_authorized": False,
                "run_id": recorded["run_id"], "assessment_id": a["assessment_id"],
                "member_key": patient_id, "as_of_at": a["as_of_at"],
                "routes": a["routes"], "human_review_required": a["human_review_required"],
                "findings": a["clinical_assessment"]["findings"]}
    except (KeyError, CanonicalStoreError, SQLAlchemyError, store.AssessmentRejected) as exc:
        raise failure(exc) from None
