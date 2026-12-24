"""Validated, organization-scoped CSV/XLSX/ZIP ingestion without touching research records."""
import csv
import hashlib
import io
import json
import math
import re
import zipfile
from datetime import date, datetime, timezone
from email import policy
from email.parser import BytesParser
from pathlib import PurePosixPath
from typing import Any
from uuid import uuid4

from openpyxl import load_workbook
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import (
    AssessmentHistory,
    AuditEvent,
    ImportJob,
    ImportRecord,
    ImportedClinicalRecord,
    ImportedMember,
    MemberAssessment,
)

MAX_UPLOAD_BYTES = 20 * 1024 * 1024
MAX_MULTIPART_OVERHEAD_BYTES = 64 * 1024
MAX_UNPACKED_BYTES = 40 * 1024 * 1024
MAX_ROWS = 10_000
MAX_PREVIEW_ROWS = 100

ALIASES = {
    "member_id": {"memberid", "memberkey", "patientid", "externalmemberid", "insurancememberid", "subscriberid", "beneficiaryid"},
    "full_name": {"name", "fullname", "membername", "patientname"},
    "age": {"age", "ageyears"},
    "gender": {"gender", "sex", "recordedsex"},
    "date_of_birth": {"dateofbirth", "dob", "birthdate"},
    "provider": {"provider", "providername", "healthcareprovider", "facility"},
    "plan_name": {"plan", "planname", "insuranceplan", "product"},
    "observed_at": {"date", "observedat", "measurementdate", "testdate", "collectiondate", "service date", "servicedate"},
    "egfr": {"egfr", "estimatedgfr", "gfr", "egfrmlmin173m2"},
    "creatinine": {"creatinine", "serumcreatinine", "cr"},
    "upcr": {"upcr", "urineproteincreatinineratio", "proteincreatinineratio"},
    "sbp": {"sbp", "systolicbloodpressure", "systolicbp"},
    "bmi": {"bmi", "bodymassindex"},
    "hemoglobin": {"hemoglobin", "hb"},
    "albumin": {"albumin", "alb"},
    "hypertension": {"hypertension", "htn"},
    "diabetes": {"diabetes", "dm"},
    "cardiovascular_disease": {"cardiovasculardisease", "cvd", "prevalenceofcvd"},
    "medical_history": {"medicalhistory", "comorbidities", "diagnoses"},
    "medication": {"medication", "medications", "medicationhistory", "drug"},
    "unit": {"unit", "units", "measurementunit"},
}
ALLOWED_FIELDS = set(ALIASES)
OBSERVATION_FIELDS = {"egfr", "creatinine", "upcr", "sbp", "bmi", "hemoglobin", "albumin"}
BOOLEAN_FIELDS = {"hypertension", "diabetes", "cardiovascular_disease"}
NUMERIC_BOUNDS = {
    "age": (0, 120), "egfr": (0, 300), "creatinine": (0, 100), "upcr": (0, 10000),
    "sbp": (30, 300), "bmi": (5, 100), "hemoglobin": (0, 40), "albumin": (0, 20),
}
RESEARCH_MEMBER_KEY = re.compile(r"^R\d{5,}$", re.IGNORECASE)


class ImportValidationError(ValueError):
    pass


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _clean_filename(name: str) -> str:
    base = name.replace("\\", "/").split("/")[-1].strip()
    base = "".join(char for char in base if char.isprintable() and char not in {"/", "\\"})
    if not base or len(base) > 255 or base in {".", ".."}:
        raise ImportValidationError("A safe file name is required")
    return base


async def read_upload_request(request) -> tuple[str, bytes]:
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > MAX_UPLOAD_BYTES + MAX_MULTIPART_OVERHEAD_BYTES:
            raise ImportValidationError("Upload exceeds the 20 MiB limit")
    content_type = request.headers.get("content-type", "")
    if content_type.lower().startswith("multipart/form-data"):
        message = BytesParser(policy=policy.default).parsebytes(
            f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode("ascii") + bytes(body)
        )
        for part in message.iter_parts():
            if part.get_param("name", header="content-disposition") == "file":
                filename = part.get_filename()
                payload = part.get_payload(decode=True)
                if filename and payload is not None:
                    if len(payload) > MAX_UPLOAD_BYTES:
                        raise ImportValidationError("Upload exceeds the 20 MiB limit")
                    return _clean_filename(filename), payload
        raise ImportValidationError("Multipart request must contain a file field named 'file'")
    filename = request.headers.get("x-file-name")
    if not filename:
        raise ImportValidationError("Set X-File-Name or submit multipart field 'file'")
    if len(body) > MAX_UPLOAD_BYTES:
        raise ImportValidationError("Upload exceeds the 20 MiB limit")
    return _clean_filename(filename), bytes(body)


def _parse_delimited(payload: bytes, filename: str) -> tuple[list[str], list[dict[str, Any]]]:
    try:
        text = payload.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ImportValidationError(f"{filename}: CSV must use UTF-8 encoding") from exc
    reader = csv.DictReader(io.StringIO(text, newline=""))
    columns = list(reader.fieldnames or [])
    if not columns or any(not str(item).strip() for item in columns) or len(set(columns)) != len(columns):
        raise ImportValidationError(f"{filename}: a unique, non-empty header row is required")
    rows = []
    for row in reader:
        if len(rows) >= MAX_ROWS:
            raise ImportValidationError(f"Uploads may contain at most {MAX_ROWS} rows")
        rows.append({str(key): value for key, value in row.items() if key is not None})
    return columns, rows


def _parse_workbook(payload: bytes, filename: str) -> tuple[list[str], list[dict[str, Any]]]:
    try:
        workbook = load_workbook(io.BytesIO(payload), read_only=True, data_only=True)
        sheet = workbook.active
        iterator = sheet.iter_rows(values_only=True)
        headers = next(iterator, None)
        if not headers:
            raise ImportValidationError(f"{filename}: worksheet is empty")
        columns = [str(value).strip() if value is not None else "" for value in headers]
        if any(not value for value in columns) or len(set(columns)) != len(columns):
            raise ImportValidationError(f"{filename}: a unique, non-empty header row is required")
        rows = []
        for cells in iterator:
            if not any(value is not None for value in cells):
                continue
            if len(rows) >= MAX_ROWS:
                raise ImportValidationError(f"Uploads may contain at most {MAX_ROWS} rows")
            rows.append({columns[index]: cells[index] if index < len(cells) else None for index in range(len(columns))})
        return columns, rows
    except ImportValidationError:
        raise
    except Exception as exc:
        raise ImportValidationError(f"{filename}: Excel workbook could not be read") from exc


def parse_upload(filename: str, payload: bytes) -> tuple[str, list[str], list[dict[str, Any]]]:
    suffix = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
    if suffix == "csv":
        columns, rows = _parse_delimited(payload, filename)
        file_type = "csv"
    elif suffix == "xlsx":
        columns, rows = _parse_workbook(payload, filename)
        file_type = "xlsx"
    elif suffix == "zip":
        try:
            archive = zipfile.ZipFile(io.BytesIO(payload))
        except zipfile.BadZipFile as exc:
            raise ImportValidationError("The ZIP file is invalid") from exc
        supported = []
        total_unpacked = 0
        for info in archive.infolist():
            safe_path = PurePosixPath(info.filename.replace("\\", "/"))
            if safe_path.is_absolute() or ".." in safe_path.parts or info.filename.startswith(("/", "\\")):
                raise ImportValidationError("ZIP contains an unsafe path")
            if info.is_dir():
                continue
            if info.flag_bits & 0x1:
                raise ImportValidationError("Encrypted ZIP members are not supported")
            extension = safe_path.suffix.lower()
            if extension not in {".csv", ".xlsx"}:
                raise ImportValidationError(f"ZIP contains unsupported file: {safe_path.name}")
            total_unpacked += info.file_size
            if total_unpacked > MAX_UNPACKED_BYTES:
                raise ImportValidationError("Unpacked ZIP content exceeds the 40 MiB limit")
            supported.append((safe_path.name, archive.read(info)))
        if not supported:
            raise ImportValidationError("ZIP must contain at least one CSV or XLSX file")
        parsed = []
        for inner_name, inner_payload in supported:
            inner = _parse_delimited(inner_payload, inner_name) if inner_name.lower().endswith(".csv") else _parse_workbook(inner_payload, inner_name)
            parsed.append(inner)
        columns = parsed[0][0]
        if any(item[0] != columns for item in parsed[1:]):
            raise ImportValidationError("Supported files in a ZIP must have the same column headers in the same order")
        rows = [row for _, current_rows in parsed for row in current_rows]
        if len(rows) > MAX_ROWS:
            raise ImportValidationError(f"Uploads may contain at most {MAX_ROWS} rows")
        file_type = "zip"
    else:
        raise ImportValidationError("Supported formats are CSV, XLSX and structured ZIP")
    if not rows:
        raise ImportValidationError("The uploaded file contains no data rows")
    return file_type, columns, rows


def normalize_column(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.casefold())


def suggest_mapping(columns: list[str]) -> dict[str, str]:
    result: dict[str, str] = {}
    for column in columns:
        token = normalize_column(column)
        matches = [field for field, aliases in ALIASES.items() if token == normalize_column(field) or token in {normalize_column(alias) for alias in aliases}]
        if len(matches) == 1 and matches[0] not in result:
            result[matches[0]] = column
    return result


def _date_value(value: Any) -> datetime | None:
    if value is None or str(value).strip() == "":
        return None
    if isinstance(value, datetime):
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=timezone.utc)
    parsed = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)


def _bool_value(value: Any) -> int:
    normalized = str(value).strip().casefold()
    if normalized in {"1", "true", "yes", "y", "positive", "present"}:
        return 1
    if normalized in {"0", "false", "no", "n", "negative", "absent"}:
        return 0
    raise ValueError("Expected yes/no, true/false, or 1/0")


def _map_row(row: dict[str, Any], mapping: dict[str, str], row_number: int) -> tuple[dict[str, Any], list[str]]:
    result: dict[str, Any] = {}
    errors: list[str] = []
    for field, column in mapping.items():
        if not column or column not in row:
            errors.append(f"Mapping for {field} refers to an unknown column")
            continue
        value = row.get(column)
        if value is None or (isinstance(value, str) and not value.strip()):
            continue
        try:
            if field == "member_id":
                result[field] = str(value).strip()
            elif field == "observed_at" or field == "date_of_birth":
                result[field] = _date_value(value).isoformat() if _date_value(value) else None
            elif field in BOOLEAN_FIELDS:
                result[field] = _bool_value(value)
            elif field in NUMERIC_BOUNDS:
                number = float(value)
                lower, upper = NUMERIC_BOUNDS[field]
                if not math.isfinite(number) or not lower <= number <= upper:
                    raise ValueError(f"Value must be between {lower} and {upper}")
                result[field] = int(number) if field == "age" else number
            else:
                result[field] = str(value).strip()
        except (ValueError, TypeError, OverflowError) as exc:
            errors.append(f"{field}: {str(exc)[:160]}")
    member_key = result.get("member_id")
    if not member_key:
        errors.append("member_id is required")
    elif len(member_key) > 128:
        errors.append("member_id exceeds 128 characters")
    elif RESEARCH_MEMBER_KEY.fullmatch(member_key):
        errors.append("Research cohort IDs cannot be imported as organizational insurance members")
    if not any(key != "member_id" for key in result):
        errors.append("At least one supported demographic, insurance, history, medication, or clinical value is required")
    if "gender" in result:
        value = result["gender"].casefold()
        if value in {"female", "f", "woman"}:
            result["gender"] = "female"
        elif value in {"male", "m", "man"}:
            result["gender"] = "male"
        elif value not in {"female", "male", "1", "2", "unknown", "other"}:
            errors.append("gender: use a recorded sex/gender value, not an unrecognized category")
    return result, errors


def validate_rows(session: Session, job: ImportJob, rows: list[dict[str, Any]]) -> tuple[list[dict], int, int, int, int, list[dict]]:
    if "member_id" not in job.mapping:
        raise ImportValidationError("Map a member identifier before validation")
    fingerprints: set[str] = set()
    errors: list[dict] = []
    valid_count = invalid_count = duplicate_count = 0
    member_ids: set[str] = set()
    preview = []
    for index, row in enumerate(rows, start=2):
        mapped, row_errors = _map_row(row, job.mapping, index)
        normalized_raw = json.dumps(row, sort_keys=True, default=str, ensure_ascii=False, separators=(",", ":"))
        fingerprint = hashlib.sha256(normalized_raw.encode("utf-8")).hexdigest()
        if fingerprint in fingerprints or session.scalar(select(ImportRecord.import_record_id).where(ImportRecord.record_fingerprint == fingerprint)):
            duplicate_count += 1
            row_errors.append("Exact duplicate row was already imported or appears earlier in this file")
        fingerprints.add(fingerprint)
        if row_errors:
            invalid_count += 1
            if len(errors) < 500:
                errors.append({"row_number": index, "errors": row_errors})
        else:
            valid_count += 1
            member_ids.add(mapped["member_id"])
        if len(preview) < MAX_PREVIEW_ROWS:
            preview.append({"row_number": index, "raw": row, "mapped": mapped, "errors": row_errors})
    return preview, valid_count, invalid_count, duplicate_count, len(member_ids), errors


def create_job(session: Session, username: str, filename: str, payload: bytes, data_source: str) -> ImportJob:
    file_type, columns, rows = parse_upload(filename, payload)
    job = ImportJob(
        job_id=str(uuid4()), file_name=filename, file_type=file_type, data_source=data_source.strip()[:128] or "uploaded file",
        uploaded_by=username, uploaded_at=utc_now(), status="mapping_required", file_sha256=hashlib.sha256(payload).hexdigest(),
        raw_file=payload, detected_columns=columns, mapping=suggest_mapping(columns), row_count=len(rows),
        valid_count=0, invalid_count=0, duplicate_count=0, unique_members_count=0, processed_count=0, failed_count=0,
        errors=[], created_member_ids=[],
    )
    session.add(job)
    session.add(AuditEvent(event_id=str(uuid4()), actor=username, run_id=None, event_type="data_import_uploaded", event_at=utc_now(), event_metadata={"job_id": job.job_id, "file_type": file_type, "row_count": len(rows), "sha256": job.file_sha256}, outcome="success"))
    session.commit()
    return job


def update_mapping(session: Session, username: str, job: ImportJob, mapping: dict[str, str]) -> ImportJob:
    columns = set(job.detected_columns)
    if not mapping or "member_id" not in mapping:
        raise ImportValidationError("A member ID column mapping is required")
    if set(mapping) - ALLOWED_FIELDS:
        raise ImportValidationError("Mapping contains unsupported target fields")
    if any(column not in columns for column in mapping.values()):
        raise ImportValidationError("Mapping refers to a column not present in the uploaded file")
    if len(set(mapping.values())) != len(mapping.values()):
        raise ImportValidationError("Each input column can be mapped to only one target field")
    job.mapping = mapping
    job.status = "mapping_required"
    job.errors = []
    job.valid_count = job.invalid_count = job.duplicate_count = job.unique_members_count = 0
    session.add(AuditEvent(event_id=str(uuid4()), actor=username, run_id=None, event_type="data_import_mapping_saved", event_at=utc_now(), event_metadata={"job_id": job.job_id, "mapped_field_count": len(mapping)}, outcome="success"))
    session.commit()
    return job


def validate_job(session: Session, job: ImportJob) -> dict:
    _, columns, rows = parse_upload(job.file_name, job.raw_file)
    if columns != job.detected_columns:
        raise ImportValidationError("Uploaded file headers changed unexpectedly")
    preview, valid, invalid, duplicates, unique_members, errors = validate_rows(session, job, rows)
    job.valid_count = valid
    job.invalid_count = invalid
    job.duplicate_count = duplicates
    job.unique_members_count = unique_members
    job.errors = errors
    job.status = "validated" if valid else "validation_failed"
    session.commit()
    return {"job_id": job.job_id, "status": job.status, "row_count": job.row_count, "valid_count": valid, "invalid_count": invalid, "duplicate_count": duplicates, "unique_members_count": unique_members, "errors": errors, "preview": preview}


def _observation_category(field: str) -> str:
    return "laboratory" if field in {"egfr", "creatinine", "upcr", "hemoglobin", "albumin"} else "vital_sign"


def process_job(session: Session, job: ImportJob) -> ImportJob:
    if job.status != "validated":
        raise ImportValidationError("Validate this import before processing it")
    started = utc_now()
    job.status = "processing"
    job.processing_started_at = started
    session.flush()
    _, _, rows = parse_upload(job.file_name, job.raw_file)
    seen: set[str] = set()
    new_member_ids: set[str] = set()
    processed = failed = 0
    errors = list(job.errors)
    for row_number, raw in enumerate(rows, start=2):
        mapped, row_errors = _map_row(raw, job.mapping, row_number)
        raw_json = json.dumps(raw, sort_keys=True, default=str, ensure_ascii=False, separators=(",", ":"))
        fingerprint = hashlib.sha256(raw_json.encode("utf-8")).hexdigest()
        if fingerprint in seen or session.scalar(select(ImportRecord.import_record_id).where(ImportRecord.record_fingerprint == fingerprint)):
            continue
        seen.add(fingerprint)
        if row_errors:
            failed += 1
            continue
        now = utc_now()
        savepoint = session.begin_nested()
        try:
            member = session.scalar(select(ImportedMember).where(ImportedMember.external_member_id == mapped["member_id"]))
            if member is None:
                member = ImportedMember(member_id=str(uuid4()), external_member_id=mapped["member_id"], demographics={}, insurance={}, medical_history={}, medication_info={}, source_name=job.data_source, created_at=now, updated_at=now)
                session.add(member)
                session.flush()
                new_member_ids.add(member.member_id)
            demographics = dict(member.demographics or {})
            insurance = dict(member.insurance or {})
            medical_history = dict(member.medical_history or {})
            medication_info = dict(member.medication_info or {})
            for key in ("full_name", "age", "gender", "date_of_birth"):
                if mapped.get(key) is not None:
                    demographics[key] = mapped[key]
            if mapped.get("plan_name"):
                insurance["plan_name"] = mapped["plan_name"]
            for key in ("hypertension", "diabetes", "cardiovascular_disease"):
                if key in mapped:
                    medical_history[key] = mapped[key]
            if mapped.get("medical_history"):
                medical_history["source_summary"] = mapped["medical_history"]
            if mapped.get("medication"):
                medication_info["source_summary"] = mapped["medication"]
            member.demographics = demographics
            member.insurance = insurance
            member.medical_history = medical_history
            member.medication_info = medication_info
            member.provider_name = mapped.get("provider") or member.provider_name
            member.source_name = job.data_source
            member.updated_at = now
            session.flush()
            source_columns = {field: job.mapping[field] for field in mapped if field in job.mapping}
            for field in OBSERVATION_FIELDS:
                if field not in mapped:
                    continue
                observation_value = {"value": mapped[field]}
                observation_payload = {"member": member.external_member_id, "field": field, "value": observation_value, "unit": mapped.get("unit"), "date": mapped.get("observed_at"), "source": job.data_source}
                observation_hash = hashlib.sha256(json.dumps(observation_payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
                if not session.scalar(select(ImportedClinicalRecord.record_id).where(ImportedClinicalRecord.record_fingerprint == observation_hash)):
                    session.add(ImportedClinicalRecord(record_id=str(uuid4()), member_id=member.member_id, import_job_id=job.job_id, category=_observation_category(field), field_name=field, value=observation_value, unit=mapped.get("unit"), observed_at=_date_value(mapped["observed_at"]) if mapped.get("observed_at") else None, source_column=source_columns[field], provenance={"job_id": job.job_id, "file_name": job.file_name, "uploaded_by": job.uploaded_by, "source": job.data_source, "row_number": row_number}, record_fingerprint=observation_hash, created_at=now))
            assessment = session.scalar(select(MemberAssessment).where(MemberAssessment.member_id == member.member_id))
            renal_observations = session.scalars(select(ImportedClinicalRecord).where(ImportedClinicalRecord.member_id == member.member_id, ImportedClinicalRecord.field_name.in_(["egfr", "creatinine"]))).all()
            dated_observation_count = len({item.observed_at.date().isoformat() for item in renal_observations if item.observed_at is not None})
            if assessment is None:
                status = "insufficient_clinical_history" if renal_observations else "screening_required"
                reason = f"{len(renal_observations)} dated or undated kidney measurement(s) are stored; no clinical prediction has been produced." if renal_observations else "No eGFR or creatinine observation is present in the imported record."
                assessment = MemberAssessment(assessment_id=str(uuid4()), member_id=member.member_id, status=status, reason=reason, next_action="Collect dated longitudinal kidney measurements and request clinician review." if renal_observations else "Obtain and review appropriate dated kidney measurements.", provider_name=member.provider_name, reviewer_username=None, last_assessed_at=None, created_at=now, updated_at=now)
                session.add(assessment)
                session.flush()
                session.add(AssessmentHistory(history_id=str(uuid4()), assessment_id=assessment.assessment_id, actor_username=job.uploaded_by, event_type="import_assessment_created", old_status=None, new_status=status, reason=reason, changed_at=now))
            elif assessment.status in {"screening_required", "insufficient_clinical_history", "processing_pending"}:
                if not renal_observations:
                    next_status = "screening_required"
                    reason = "No eGFR or creatinine observation is present in the imported record."
                    next_action = "Obtain and review appropriate dated kidney measurements."
                elif dated_observation_count < 3:
                    next_status = "insufficient_clinical_history"
                    reason = f"Only {dated_observation_count} distinct dated kidney observation(s) are available; clinical prediction remains withheld."
                    next_action = "Collect additional dated kidney measurements and request clinician review."
                else:
                    next_status = "processing_pending"
                    reason = "Dated observations were added; clinician review is pending and no live clinical prediction is available."
                    next_action = "Route the imported record to an authorized clinical reviewer."
                if next_status != assessment.status or next_action != assessment.next_action:
                    previous_status = assessment.status
                    assessment.status = next_status
                    assessment.reason = reason
                    assessment.next_action = next_action
                    assessment.updated_at = now
                    session.add(AssessmentHistory(history_id=str(uuid4()), assessment_id=assessment.assessment_id, actor_username=job.uploaded_by, event_type="incremental_reassessment", old_status=previous_status, new_status=next_status, reason=reason, changed_at=now))
            record = ImportRecord(import_record_id=str(uuid4()), job_id=job.job_id, row_number=row_number, member_id=member.member_id, record_fingerprint=fingerprint, mapped_data=mapped, status="processed", error_details=[], processed_at=now)
            session.add(record)
            savepoint.commit()
            processed += 1
        except Exception as exc:
            savepoint.rollback()
            failed += 1
            if len(errors) < 500:
                errors.append({"row_number": row_number, "errors": [f"Processing failed: {type(exc).__name__}"]})
    completed = utc_now()
    job.status = "completed" if failed == 0 else "partial"
    job.processed_count = processed
    job.failed_count = failed
    job.created_member_ids = sorted(new_member_ids)
    job.errors = errors
    job.processing_completed_at = completed
    job.duration_ms = max(0, (completed - started).total_seconds() * 1000)
    session.add(AuditEvent(event_id=str(uuid4()), actor=job.uploaded_by, run_id=None, event_type="data_import_processed", event_at=completed, event_metadata={"job_id": job.job_id, "records_processed": processed, "records_failed": failed, "new_members": len(new_member_ids)}, outcome=job.status))
    session.commit()
    return job
