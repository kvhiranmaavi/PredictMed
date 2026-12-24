"""Administrator-managed external JSON feeds and persistent synchronization schedules."""
import asyncio
import csv
import io
import logging
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.auth import require_roles
from app.db import SessionLocal, get_db
from app.db.models import AuditEvent, DataSource, ImportJob, SyncExecution, SyncSchedule, UserAccount
from app.schemas.admin import DataSourceCreate, ScheduleCreate
from app.services.import_service import ImportValidationError, create_job, process_job, validate_job
from app.services.integration_service import IntegrationError, decrypt_credential, encrypt_credential, request_json, validate_url

logger = logging.getLogger("predictmed.api.data_sources")
router = APIRouter(prefix="/admin/data-sources", tags=["administrator external data sources"])


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _source(db: Session, source_id: str) -> DataSource:
    value = db.get(DataSource, source_id)
    if value is None:
        raise HTTPException(404, "Data source not found")
    return value


def _schedule_next(frequency: str, base: datetime | None = None) -> datetime:
    current = base or now_utc()
    return current + {"hourly": timedelta(hours=1), "daily": timedelta(days=1), "weekly": timedelta(days=7)}[frequency]


def source_summary(source: DataSource, schedule: SyncSchedule | None = None) -> dict:
    return {
        "source_id": source.source_id,
        "name": source.name,
        "base_url": source.base_url,
        "is_active": source.is_active,
        "last_checked_at": source.last_checked_at,
        "last_status": source.last_status,
        "last_error": source.last_error,
        "schedule": None if schedule is None else {"schedule_id": schedule.schedule_id, "frequency": schedule.frequency, "is_enabled": schedule.is_enabled, "next_run_at": schedule.next_run_at, "last_started_at": schedule.last_started_at, "last_finished_at": schedule.last_finished_at, "last_status": schedule.last_status, "last_error": schedule.last_error, "consecutive_failures": schedule.consecutive_failures},
    }


@router.get("")
def list_sources(user: UserAccount = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    sources = db.scalars(select(DataSource).order_by(DataSource.name)).all()
    return [source_summary(source, db.scalar(select(SyncSchedule).where(SyncSchedule.source_id == source.source_id))) for source in sources]


@router.post("", status_code=201)
def create_source(payload: DataSourceCreate, user: UserAccount = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    if db.scalar(select(DataSource.source_id).where(DataSource.name == payload.name.strip())):
        raise HTTPException(409, "A data source with this name already exists")
    try:
        url = validate_url(payload.base_url)
        encrypted = encrypt_credential(payload.bearer_token)
    except IntegrationError as exc:
        raise HTTPException(422 if "URL" in str(exc) or "address" in str(exc) else 503, str(exc)) from exc
    source = DataSource(source_id=str(uuid4()), name=payload.name.strip(), base_url=url, encrypted_credentials=encrypted, is_active=False, last_checked_at=None, last_status="connection_not_tested", last_error=None, created_by=user.username, created_at=now_utc(), updated_at=now_utc())
    db.add(source)
    db.add(AuditEvent(event_id=str(uuid4()), actor=user.username, run_id=None, event_type="data_source_created", event_at=now_utc(), event_metadata={"source_id": source.source_id, "source_name": source.name}, outcome="success"))
    db.commit()
    return source_summary(source)


@router.post("/{source_id}/test")
async def test_source(source_id: str, user: UserAccount = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    source = _source(db, source_id)
    try:
        token = decrypt_credential(source.encrypted_credentials)
        body = await request_json(source.base_url, token)
        if not isinstance(body, (dict, list)):
            raise IntegrationError("Source health response must be a JSON object or array")
        source.is_active = True
        source.last_status = "connected"
        source.last_error = None
        outcome = "success"
        message = "Connection validated; no records were imported by this check."
    except IntegrationError as exc:
        source.is_active = False
        source.last_status = "connection_failed"
        source.last_error = str(exc)[:512]
        outcome = "failed"
        message = str(exc)
    source.last_checked_at = now_utc()
    source.updated_at = source.last_checked_at
    db.add(AuditEvent(event_id=str(uuid4()), actor=user.username, run_id=None, event_type="data_source_connection_tested", event_at=source.last_checked_at, event_metadata={"source_id": source_id}, outcome=outcome))
    db.commit()
    if not source.is_active:
        raise HTTPException(503, message)
    return source_summary(source)


async def execute_source_sync(db: Session, source: DataSource, actor: str, schedule: SyncSchedule | None = None) -> SyncExecution:
    if not source.is_active:
        raise IntegrationError("Source must pass connection validation before synchronization")
    started = now_utc()
    execution = SyncExecution(execution_id=str(uuid4()), schedule_id=schedule.schedule_id if schedule else "manual", source_id=source.source_id, started_at=started, completed_at=None, status="running", records_received=0, records_processed=0, error_message=None)
    # Manual sync uses a real persisted schedule row so the FK and history are always valid.
    if schedule is None:
        schedule = db.scalar(select(SyncSchedule).where(SyncSchedule.source_id == source.source_id))
        if schedule is None:
            schedule = SyncSchedule(schedule_id=str(uuid4()), source_id=source.source_id, frequency="daily", is_enabled=False, next_run_at=started, last_status="manual", consecutive_failures=0, created_by=actor, created_at=started)
            db.add(schedule)
            db.flush()
        execution.schedule_id = schedule.schedule_id
    db.add(execution)
    if schedule:
        schedule.last_started_at = started
        schedule.last_status = "running"
    db.commit()
    try:
        token = decrypt_credential(source.encrypted_credentials)
        response = await request_json(source.base_url, token)
        records = response.get("records") if isinstance(response, dict) else response
        if not isinstance(records, list) or not records or len(records) > 10_000 or not all(isinstance(item, dict) for item in records):
            raise IntegrationError("Feed response must contain 1–10000 JSON object records")
        columns = list(dict.fromkeys(key for item in records for key in item))
        if not columns:
            raise IntegrationError("Feed records contain no fields")
        output = io.StringIO(newline="")
        writer = csv.DictWriter(output, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(records)
        job = create_job(db, actor, f"{source.name}-sync.csv", output.getvalue().encode("utf-8"), source.name)
        execution.records_received = len(records)
        job = validate_job(db, job)
        if job["valid_count"] == 0:
            raise IntegrationError("Feed returned no valid records under the supported mapping contract")
        persisted_job = db.get(ImportJob, job["job_id"])
        completed_job = process_job(db, persisted_job)
        execution.status = "completed" if completed_job.status == "completed" else "partial"
        execution.records_processed = completed_job.processed_count
        source.last_status = "synchronized"
        source.last_error = None
        if schedule:
            schedule.consecutive_failures = 0
            schedule.last_status = execution.status
            schedule.last_error = None
            schedule.next_run_at = _schedule_next(schedule.frequency, started)
        db.add(AuditEvent(event_id=str(uuid4()), actor=actor, run_id=None, event_type="external_sync_completed", event_at=now_utc(), event_metadata={"source_id": source.source_id, "job_id": completed_job.job_id, "records_received": len(records), "records_processed": completed_job.processed_count}, outcome=execution.status))
    except Exception as exc:
        db.rollback()
        execution = db.get(SyncExecution, execution.execution_id)
        schedule = db.get(SyncSchedule, schedule.schedule_id) if schedule else None
        source = db.get(DataSource, source.source_id)
        if execution:
            execution.status = "failed"
            execution.error_message = str(exc)[:512]
            execution.completed_at = now_utc()
        if source:
            source.last_status = "sync_failed"
            source.last_error = str(exc)[:512]
        if schedule:
            schedule.consecutive_failures += 1
            schedule.last_status = "failed"
            schedule.last_error = str(exc)[:512]
            schedule.next_run_at = now_utc() + timedelta(minutes=min(60, 5 * schedule.consecutive_failures))
            if schedule.consecutive_failures >= 5:
                schedule.is_enabled = False
        db.add(AuditEvent(event_id=str(uuid4()), actor=actor, run_id=None, event_type="external_sync_failed", event_at=now_utc(), event_metadata={"source_id": source.source_id if source else "", "error_type": type(exc).__name__}, outcome="failed"))
    execution.completed_at = now_utc()
    if schedule:
        schedule.last_finished_at = execution.completed_at
    db.commit()
    return execution


@router.post("/{source_id}/sync")
async def manual_sync(source_id: str, user: UserAccount = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    source = _source(db, source_id)
    execution = await execute_source_sync(db, source, user.username)
    if execution.status == "failed":
        raise HTTPException(503, "Synchronization failed; inspect the persisted source and sync status")
    return {"execution_id": execution.execution_id, "status": execution.status, "records_received": execution.records_received, "records_processed": execution.records_processed}


@router.post("/{source_id}/schedule")
def set_schedule(source_id: str, payload: ScheduleCreate, user: UserAccount = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    source = _source(db, source_id)
    if not source.is_active:
        raise HTTPException(409, "Validate the external source connection before scheduling synchronization")
    schedule = db.scalar(select(SyncSchedule).where(SyncSchedule.source_id == source_id))
    if schedule is None:
        schedule = SyncSchedule(schedule_id=str(uuid4()), source_id=source_id, frequency=payload.frequency, is_enabled=True, next_run_at=_schedule_next(payload.frequency), last_status="scheduled", consecutive_failures=0, created_by=user.username, created_at=now_utc())
        db.add(schedule)
    else:
        schedule.frequency = payload.frequency
        schedule.is_enabled = True
        schedule.next_run_at = _schedule_next(payload.frequency)
        schedule.last_status = "scheduled"
        schedule.consecutive_failures = 0
        schedule.last_error = None
    db.add(AuditEvent(event_id=str(uuid4()), actor=user.username, run_id=None, event_type="sync_schedule_changed", event_at=now_utc(), event_metadata={"source_id": source_id, "frequency": payload.frequency, "enabled": True}, outcome="success"))
    db.commit()
    return source_summary(source, schedule)


@router.delete("/{source_id}/schedule")
def disable_schedule(source_id: str, user: UserAccount = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    _source(db, source_id)
    schedule = db.scalar(select(SyncSchedule).where(SyncSchedule.source_id == source_id))
    if schedule:
        schedule.is_enabled = False
        schedule.last_status = "disabled"
        db.add(AuditEvent(event_id=str(uuid4()), actor=user.username, run_id=None, event_type="sync_schedule_changed", event_at=now_utc(), event_metadata={"source_id": source_id, "enabled": False}, outcome="success"))
        db.commit()
    return {"source_id": source_id, "schedule_enabled": False}


@router.get("/{source_id}/history")
def sync_history(source_id: str, limit: int = 50, user: UserAccount = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    _source(db, source_id)
    rows = db.scalars(select(SyncExecution).where(SyncExecution.source_id == source_id).order_by(SyncExecution.started_at.desc()).limit(min(max(limit, 1), 200))).all()
    return [{"execution_id": row.execution_id, "schedule_id": row.schedule_id, "started_at": row.started_at, "completed_at": row.completed_at, "status": row.status, "records_received": row.records_received, "records_processed": row.records_processed, "error_message": row.error_message} for row in rows]


async def synchronization_loop() -> None:
    """Poll persisted due schedules; one schedule is advanced before network I/O to avoid duplicate work."""
    while True:
        await asyncio.sleep(30)
        if SessionLocal is None:
            continue
        try:
            with SessionLocal() as db:
                due = db.scalars(select(SyncSchedule).where(SyncSchedule.is_enabled.is_(True), SyncSchedule.next_run_at <= now_utc()).order_by(SyncSchedule.next_run_at).limit(10)).all()
                for schedule in due:
                    source = db.get(DataSource, schedule.source_id)
                    if source is None or not source.is_active:
                        schedule.is_enabled = False
                        schedule.last_status = "source_inactive"
                        db.commit()
                        continue
                    schedule.next_run_at = _schedule_next(schedule.frequency)
                    db.commit()
                    await execute_source_sync(db, source, schedule.created_by, schedule)
        except Exception:
            logger.exception("Scheduled synchronization cycle failed")
