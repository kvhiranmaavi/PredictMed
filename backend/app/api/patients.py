
from fastapi import APIRouter, Depends, HTTPException, Query

from app.api.auth import current_user, require_roles
from app.schemas.patient import Patient, PatientHistory
from app.db import get_db
from sqlalchemy.orm import Session
from app.services.patient_service import PatientService

router = APIRouter(prefix="/patients", tags=["patients"])


def service(db: Session = Depends(get_db)) -> PatientService:
    try:
        return PatientService(session=db)
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/search", response_model=list[Patient], dependencies=[Depends(require_roles("admin", "doctor"))])
def search_patients(q: str = Query(min_length=1, max_length=64), limit: int = Query(50, ge=1, le=200), db: Session = Depends(get_db)):
    return service(db).search(q, limit)


@router.get("", response_model=list[Patient], dependencies=[Depends(require_roles("admin", "doctor"))])
def list_patients(
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    gender: int | None = Query(None, ge=1, le=2),
    db: Session = Depends(get_db),
):
    return service(db).list_patients(offset, limit, gender)


@router.get("/{patient_id}/history", response_model=list[PatientHistory], dependencies=[Depends(require_roles("admin", "doctor"))])
def patient_history(patient_id: str, db: Session = Depends(get_db)):
    records = service(db).get_history(patient_id)
    if not records:
        raise HTTPException(status_code=404, detail="Patient not found")
    return records


@router.get("/{patient_id}", response_model=Patient, dependencies=[Depends(require_roles("admin", "doctor"))])
def get_patient(patient_id: str, db: Session = Depends(get_db)):
    record = service(db).get_patient(patient_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Patient not found")
    return record
