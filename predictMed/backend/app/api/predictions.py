"""Authenticated read-only predictions. Actual dispatch is an explicit local job."""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from app.api.agents import research_reviewer
from app.db import get_db
from app.services import research_predictions as store
from app.services.canonical_store import CanonicalStoreError

router = APIRouter(tags=["prediction research"], dependencies=[Depends(research_reviewer)])


def failure(exc):
    return HTTPException(404, "Research run or record not found") if isinstance(exc, KeyError) else HTTPException(503, "Research prediction storage unavailable")


@router.get("/predictions/research-runs/latest")
def latest(db: Session = Depends(get_db)):
    try:
        return store.get_run(db)
    except (KeyError, CanonicalStoreError, SQLAlchemyError) as exc:
        raise failure(exc) from None


@router.get("/predictions/research-runs/{run_id}")
def run_summary(run_id: str, db: Session = Depends(get_db)):
    try:
        return store.get_run(db, run_id)
    except (KeyError, CanonicalStoreError, SQLAlchemyError) as exc:
        raise failure(exc) from None


@router.get("/predictions/research-runs/{run_id}/records")
def records(run_id: str, offset: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
            db: Session = Depends(get_db)):
    try:
        return {"research_only": True, "clinical_dispatch_authorized": False,
                "records": store.list_records(db, run_id, offset, limit)}
    except (KeyError, CanonicalStoreError, SQLAlchemyError) as exc:
        raise failure(exc) from None


@router.get("/patients/{patient_id}/prediction")
def prediction(patient_id: str, run_id: str | None = Query(None, max_length=64),
               db: Session = Depends(get_db)):
    try:
        return store.get_prediction(db, patient_id, run_id)
    except (KeyError, CanonicalStoreError, SQLAlchemyError) as exc:
        raise failure(exc) from None
