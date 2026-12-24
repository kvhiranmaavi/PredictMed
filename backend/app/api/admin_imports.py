from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.auth import require_roles
from app.db import get_db
from app.db.models import ImportJob, UserAccount
from app.schemas.admin import ImportJobRecord, ImportMappingInput, ImportUploadResponse, ImportValidationResponse
from app.services.import_service import (
    ImportValidationError,
    create_job,
    parse_upload,
    process_job,
    read_upload_request,
    update_mapping,
    validate_job,
)

router = APIRouter(prefix="/admin/imports", tags=["administrator data integration"])


def _job_or_404(db: Session, job_id: str) -> ImportJob:
    job = db.get(ImportJob, job_id)
    if job is None:
        raise HTTPException(404, "Import job not found")
    return job


@router.post("/upload", response_model=ImportUploadResponse, status_code=201)
async def upload_import(
    request: Request,
    data_source: str = Query(default="uploaded file", max_length=128),
    user: UserAccount = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    try:
        filename, payload = await read_upload_request(request)
        job = create_job(db, user.username, filename, payload, data_source)
    except ImportValidationError as exc:
        raise HTTPException(422, str(exc)) from exc
    return ImportUploadResponse(job_id=job.job_id, file_name=job.file_name, file_type=job.file_type, status=job.status, row_count=job.row_count, detected_columns=job.detected_columns, suggested_mapping=job.mapping)


@router.get("", response_model=list[ImportJobRecord])
def list_imports(
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    user: UserAccount = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    rows = db.scalars(select(ImportJob).order_by(ImportJob.uploaded_at.desc()).offset(offset).limit(limit)).all()
    return rows


@router.get("/{job_id}")
def get_import(job_id: str, user: UserAccount = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    job = _job_or_404(db, job_id)
    return {**ImportJobRecord.model_validate(job, from_attributes=True).model_dump(mode="json"), "detected_columns": job.detected_columns, "mapping": job.mapping, "errors": job.errors}


@router.put("/{job_id}/mapping")
def save_import_mapping(job_id: str, payload: ImportMappingInput, user: UserAccount = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    job = _job_or_404(db, job_id)
    if job.status in {"processing", "completed", "partial"}:
        raise HTTPException(409, "Processed imports cannot be remapped")
    try:
        update_mapping(db, user.username, job, payload.mapping)
    except ImportValidationError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"job_id": job.job_id, "status": job.status, "mapping": job.mapping}


@router.post("/{job_id}/validate", response_model=ImportValidationResponse)
def validate_import(job_id: str, user: UserAccount = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    job = _job_or_404(db, job_id)
    if job.status in {"processing", "completed", "partial"}:
        raise HTTPException(409, "Processed imports cannot be revalidated")
    try:
        return validate_job(db, job)
    except ImportValidationError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/{job_id}/process", response_model=ImportJobRecord)
def process_import(job_id: str, user: UserAccount = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    job = _job_or_404(db, job_id)
    if job.uploaded_by != user.username and job.status == "processing":
        raise HTTPException(409, "Import is already processing")
    try:
        job = process_job(db, job)
    except ImportValidationError as exc:
        raise HTTPException(409, str(exc)) from exc
    except Exception as exc:
        db.rollback()
        current = db.get(ImportJob, job_id)
        if current:
            current.status = "failed"
            current.failed_count = max(current.failed_count, current.valid_count)
            current.processing_completed_at = __import__("datetime").datetime.now(__import__("datetime").timezone.utc)
            current.errors = list(current.errors or []) + [{"row_number": 0, "errors": ["Import processing failed; see backend logs"]}]
            db.commit()
        raise HTTPException(503, "Import processing failed") from exc
    return job


@router.get("/{job_id}/errors")
def import_errors(job_id: str, user: UserAccount = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    job = _job_or_404(db, job_id)
    return {"job_id": job_id, "invalid_count": job.invalid_count, "failed_count": job.failed_count, "errors": job.errors}


@router.get("/{job_id}/report.csv")
def import_report(job_id: str, user: UserAccount = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    import csv
    import io
    from fastapi.responses import StreamingResponse

    job = _job_or_404(db, job_id)
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["row_number", "error"])
    for item in job.errors:
        writer.writerow([item.get("row_number", ""), "; ".join(item.get("errors", []))])
    return StreamingResponse(iter([output.getvalue()]), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="import-{job_id}-errors.csv"'})
