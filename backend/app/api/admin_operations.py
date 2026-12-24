"""Persistent administrator and nurse workflows over organization-imported records."""
import csv
import io
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response, StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.auth import require_roles
from app.core import auth
from app.db import get_db
from app.db.models import (
    AssessmentHistory,
    AuditEvent,
    CareFollowUp,
    ImportJob,
    ImportedClinicalRecord,
    ImportedMember,
    MemberAssessment,
    NurseCapacity,
    OperationalAnalyticsSettings,
    PatientAssignment,
    UserAccount,
)
from app.schemas.admin import (
    AnalyticsUpdate,
    AssignmentInput,
    AssessmentUpdate,
    CapacityUpdate,
    FollowUpCreate,
    StaffCreate,
    StaffUpdate,
)

router = APIRouter(prefix="/admin", tags=["administrator operations"])
ASSIGNABLE_ASSESSMENT_STATUSES = {"screening_required", "insufficient_clinical_history", "clinical_review_required", "processing_pending"}
ASSESSMENT_STATUSES = ["successfully_assessed", "screening_required", "insufficient_clinical_history", "clinical_review_required", "outside_assessment_eligibility", "processing_pending"]


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def audit(db: Session, actor: str, event_type: str, outcome: str = "success", metadata: dict | None = None) -> None:
    db.add(AuditEvent(event_id=str(uuid4()), actor=actor, run_id=None, event_type=event_type, event_at=now_utc(), event_metadata=metadata or {}, outcome=outcome))


def require_member(db: Session, member_id: str) -> ImportedMember:
    member = db.get(ImportedMember, member_id)
    if member is None:
        raise HTTPException(404, "Organization member not found")
    return member


def active_assignment(db: Session, member_id: str) -> PatientAssignment | None:
    return db.scalar(select(PatientAssignment).where(PatientAssignment.member_id == member_id, PatientAssignment.status == "active").order_by(PatientAssignment.assigned_at.desc()))


def member_summary(db: Session, member: ImportedMember, include_detail: bool = False) -> dict:
    assessment = db.scalar(select(MemberAssessment).where(MemberAssessment.member_id == member.member_id))
    assignment = active_assignment(db, member.member_id)
    result = {
        "member_id": member.member_id,
        "external_member_id": member.external_member_id,
        "demographics": member.demographics,
        "insurance": member.insurance,
        "provider_name": member.provider_name,
        "source_name": member.source_name,
        "created_at": member.created_at,
        "updated_at": member.updated_at,
        "assessment": None if assessment is None else {
            "assessment_id": assessment.assessment_id, "status": assessment.status, "reason": assessment.reason,
            "next_action": assessment.next_action, "provider_name": assessment.provider_name,
            "reviewer_username": assessment.reviewer_username, "last_assessed_at": assessment.last_assessed_at,
            "updated_at": assessment.updated_at,
        },
        "assignment": None if assignment is None else {"assignment_id": assignment.assignment_id, "nurse_username": assignment.nurse_username, "status": assignment.status, "assigned_at": assignment.assigned_at},
    }
    if include_detail:
        result["medical_history"] = member.medical_history
        result["medication_info"] = member.medication_info
        result["observations"] = [
            {"field_name": row.field_name, "value": row.value, "unit": row.unit, "observed_at": row.observed_at, "source_column": row.source_column, "source": row.provenance.get("source"), "file_name": row.provenance.get("file_name")}
            for row in db.scalars(select(ImportedClinicalRecord).where(ImportedClinicalRecord.member_id == member.member_id).order_by(ImportedClinicalRecord.observed_at, ImportedClinicalRecord.created_at)).all()
        ]
    return result


@router.get("/dashboard")
def dashboard(user: UserAccount = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    total = db.scalar(select(func.count()).select_from(ImportedMember)) or 0
    counts = {status: db.scalar(select(func.count()).select_from(MemberAssessment).where(MemberAssessment.status == status)) or 0 for status in ASSESSMENT_STATUSES}
    assigned = db.scalar(select(func.count()).select_from(PatientAssignment).where(PatientAssignment.status == "active")) or 0
    assigned_assessments = db.scalar(select(func.count()).select_from(MemberAssessment).join(PatientAssignment, PatientAssignment.member_id == MemberAssessment.member_id).where(MemberAssessment.status.in_(ASSIGNABLE_ASSESSMENT_STATUSES), PatientAssignment.status == "active")) or 0
    latest_import = db.scalar(select(func.max(ImportJob.processing_completed_at)))
    latest_sync = db.scalar(select(func.max(AuditEvent.event_at)).where(AuditEvent.event_type == "external_sync_completed", AuditEvent.outcome == "success"))
    jobs = db.scalars(select(ImportJob).order_by(ImportJob.uploaded_at.desc()).limit(1)).first()
    open_review = counts["clinical_review_required"]
    attention = counts["screening_required"] + counts["insufficient_clinical_history"] + (jobs.failed_count if jobs and jobs.status == "failed" else 0)
    return {
        "generated_at": now_utc(),
        "connection_status": "connected",
        "processing_status": jobs.status if jobs else "idle",
        "last_synchronization_at": max([value for value in (latest_import, latest_sync) if value is not None], default=None),
        "total_members": total,
        "risk_assessed": counts["successfully_assessed"],
        "awaiting_assignment": max(0, (db.scalar(select(func.count()).select_from(MemberAssessment).where(MemberAssessment.status.in_(ASSIGNABLE_ASSESSMENT_STATUSES))) or 0) - assigned_assessments),
        "records_requiring_attention": max(0, attention),
        "assessment_coverage": counts,
        "care_operations": {
            "pending_review": counts["clinical_review_required"], "assigned_cases": assigned,
            "clinical_escalations": counts["clinical_review_required"],
            "returned_cases": db.scalar(select(func.count()).select_from(PatientAssignment).where(PatientAssignment.status == "returned")) or 0,
            "follow_up_pending": db.scalar(select(func.count()).select_from(CareFollowUp).where(CareFollowUp.status == "pending")) or 0,
            "completed_cases": counts["successfully_assessed"],
        },
        "import_monitor": {
            "records_received": db.scalar(select(func.coalesce(func.sum(ImportJob.row_count), 0))) or 0,
            "records_processed": db.scalar(select(func.coalesce(func.sum(ImportJob.processed_count), 0))) or 0,
            "unique_members_identified": total,
            "clinical_eligibility_evaluated": False,
            "members_requiring_screening": counts["screening_required"],
            "members_requiring_additional_history": counts["insufficient_clinical_history"],
            "records_requiring_correction": db.scalar(select(func.coalesce(func.sum(ImportJob.invalid_count + ImportJob.failed_count), 0))) or 0,
            "assessments_completed": counts["successfully_assessed"],
            "processing_failures": db.scalar(select(func.coalesce(func.sum(ImportJob.failed_count), 0))) or 0,
        },
    }


@router.get("/members")
def list_organization_members(
    q: str | None = Query(default=None, max_length=128),
    status: str | None = Query(default=None, max_length=40),
    age_group: str | None = Query(default=None, pattern="^(under45|45to64|65plus)$"),
    diabetes: bool | None = None,
    hypertension: bool | None = None,
    provider: str | None = Query(default=None, max_length=128),
    updated_after: datetime | None = None,
    updated_before: datetime | None = None,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    user: UserAccount = Depends(require_roles("admin", "doctor")),
    db: Session = Depends(get_db),
):
    query = select(ImportedMember).order_by(ImportedMember.updated_at.desc())
    if q:
        query = query.where(ImportedMember.external_member_id.ilike(f"%{q.strip()}%"))
    members = db.scalars(query).all()
    results = []
    for member in members:
        assessment = db.scalar(select(MemberAssessment).where(MemberAssessment.member_id == member.member_id))
        if status and (assessment is None or assessment.status != status):
            continue
        age = member.demographics.get("age")
        if age_group and (age is None or (age_group == "under45" and age >= 45) or (age_group == "45to64" and not 45 <= age < 65) or (age_group == "65plus" and age < 65)):
            continue
        if diabetes is not None and bool(member.medical_history.get("diabetes")) != diabetes:
            continue
        if hypertension is not None and bool(member.medical_history.get("hypertension")) != hypertension:
            continue
        if provider and provider.casefold() not in (member.provider_name or "").casefold():
            continue
        if updated_after or updated_before:
            if assessment is None or (updated_after and assessment.updated_at < updated_after) or (updated_before and assessment.updated_at > updated_before):
                continue
        if user.role == "doctor" and (assessment is None or assessment.status != "clinical_review_required"):
            continue
        results.append(member_summary(db, member))
    return {"items": results[offset:offset + limit], "offset": offset, "limit": limit, "total": len(results)}


@router.get("/assessment-trends")
def assessment_trends(user: UserAccount = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    cutoff = now_utc() - timedelta(days=365)
    events = db.scalars(select(AssessmentHistory).where(AssessmentHistory.changed_at >= cutoff).order_by(AssessmentHistory.changed_at)).all()
    buckets: dict[str, dict] = {}
    for event in events:
        month = event.changed_at.strftime("%Y-%m")
        bucket = buckets.setdefault(month, {"month": month, **{status: 0 for status in ASSESSMENT_STATUSES}})
        bucket[event.new_status] = bucket.get(event.new_status, 0) + 1
    return sorted(buckets.values(), key=lambda item: item["month"])


@router.get("/assessment-gaps")
def assessment_gaps(user: UserAccount = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    rows = db.scalars(select(MemberAssessment).where(MemberAssessment.status.in_(["screening_required", "insufficient_clinical_history"]))).all()
    counts: dict[str, int] = {}
    for row in rows:
        key = f"{row.status}: {row.reason}"
        counts[key] = counts.get(key, 0) + 1
    return [{"reason": reason, "count": count} for reason, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))]


@router.get("/members/{member_id}")
def get_organization_member(member_id: str, user: UserAccount = Depends(require_roles("admin", "doctor", "nurse")), db: Session = Depends(get_db)):
    member = require_member(db, member_id)
    if user.role == "nurse":
        assignment = active_assignment(db, member_id)
        if assignment is None or assignment.nurse_username != user.username:
            raise HTTPException(403, "Member is not assigned to this nurse")
    if user.role == "doctor":
        assessment = db.scalar(select(MemberAssessment).where(MemberAssessment.member_id == member_id))
        if assessment is None or assessment.status != "clinical_review_required":
            raise HTTPException(403, "Doctor access is limited to clinical review cases")
    return member_summary(db, member, include_detail=True)


@router.put("/members/{member_id}/assessment")
def update_assessment(member_id: str, payload: AssessmentUpdate, user: UserAccount = Depends(require_roles("admin", "doctor")), db: Session = Depends(get_db)):
    member = require_member(db, member_id)
    assessment = db.scalar(select(MemberAssessment).where(MemberAssessment.member_id == member_id))
    if user.role == "doctor" and (assessment is None or assessment.status != "clinical_review_required"):
        raise HTTPException(403, "Doctor assessment access is limited to clinical review cases")
    now = now_utc()
    old_status = assessment.status if assessment else None
    if assessment is None:
        assessment = MemberAssessment(assessment_id=str(uuid4()), member_id=member_id, status=payload.status, reason=payload.reason, next_action=payload.next_action, provider_name=payload.provider_name or member.provider_name, reviewer_username=user.username if user.role == "doctor" else payload.reviewer_username, last_assessed_at=None, created_at=now, updated_at=now)
        db.add(assessment)
        db.flush()
    else:
        assessment.status = payload.status
        assessment.reason = payload.reason
        assessment.next_action = payload.next_action
        assessment.provider_name = payload.provider_name or assessment.provider_name or member.provider_name
        assessment.reviewer_username = user.username if user.role == "doctor" else payload.reviewer_username or assessment.reviewer_username
        assessment.updated_at = now
    if payload.status == "successfully_assessed":
        assessment.last_assessed_at = now
    db.add(AssessmentHistory(history_id=str(uuid4()), assessment_id=assessment.assessment_id, actor_username=user.username, event_type="assessment_status_changed", old_status=old_status, new_status=payload.status, reason=payload.reason, changed_at=now))
    audit(db, user.username, "member_assessment_changed", metadata={"member_id": member_id, "from": old_status, "to": payload.status})
    db.commit()
    return member_summary(db, member)


@router.get("/members/{member_id}/assessment/history")
def assessment_history(member_id: str, user: UserAccount = Depends(require_roles("admin", "doctor")), db: Session = Depends(get_db)):
    require_member(db, member_id)
    assessment = db.scalar(select(MemberAssessment).where(MemberAssessment.member_id == member_id))
    if assessment is None:
        return []
    if user.role == "doctor" and assessment.status != "clinical_review_required" and assessment.reviewer_username != user.username:
        raise HTTPException(403, "Doctor assessment history is limited to assigned clinical review cases")
    rows = db.scalars(select(AssessmentHistory).where(AssessmentHistory.assessment_id == assessment.assessment_id).order_by(AssessmentHistory.changed_at)).all()
    return [{"history_id": row.history_id, "event_type": row.event_type, "actor_username": row.actor_username, "old_status": row.old_status, "new_status": row.new_status, "reason": row.reason, "changed_at": row.changed_at} for row in rows]


@router.get("/members.csv")
def export_members_csv(status: str | None = None, q: str | None = None, user: UserAccount = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["Member ID", "Assessment status", "Reason", "Next action", "Provider", "Updated at"])
    query = select(ImportedMember).order_by(ImportedMember.external_member_id)
    if q:
        query = query.where(ImportedMember.external_member_id.ilike(f"%{q}%"))
    for member in db.scalars(query).all():
        assessment = db.scalar(select(MemberAssessment).where(MemberAssessment.member_id == member.member_id))
        if status and (assessment is None or assessment.status != status):
            continue
        writer.writerow([member.external_member_id, assessment.status if assessment else "", assessment.reason if assessment else "", assessment.next_action if assessment else "", member.provider_name or "", assessment.updated_at.isoformat() if assessment else ""])
    return StreamingResponse(iter([output.getvalue()]), media_type="text/csv", headers={"Content-Disposition": "attachment; filename=member-assessment-report.csv"})


def pdf_report(lines: list[str]) -> bytes:
    safe = [line.encode("ascii", "replace").decode("ascii")[:110].replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") for line in lines]
    commands = ["BT", "/F1 9 Tf", "40 800 Td"]
    for index, line in enumerate(safe[:75]):
        if index:
            commands.append("0 -10 Td")
        commands.append(f"({line}) Tj")
    commands.append("ET")
    stream = "\n".join(commands).encode("ascii")
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>", b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 842] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>", b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>", b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream"]
    output = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for number, obj in enumerate(objects, start=1):
        offsets.append(len(output))
        output.extend(f"{number} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref = len(output)
    output.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode())
    for offset in offsets[1:]:
        output.extend(f"{offset:010} 00000 n \n".encode())
    output.extend(f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode())
    return bytes(output)


@router.get("/members.pdf")
def export_members_pdf(status: str | None = None, q: str | None = None, user: UserAccount = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    lines = ["PredictMed member assessment report", f"Generated {now_utc().isoformat()}", "Research and imported organization records are stored separately.", ""]
    query = select(ImportedMember).order_by(ImportedMember.external_member_id)
    if q:
        query = query.where(ImportedMember.external_member_id.ilike(f"%{q}%"))
    for member in db.scalars(query.limit(75)).all():
        assessment = db.scalar(select(MemberAssessment).where(MemberAssessment.member_id == member.member_id))
        if status and (assessment is None or assessment.status != status):
            continue
        lines.append(f"{member.external_member_id} | {assessment.status if assessment else 'not assessed'} | {assessment.reason if assessment else 'No assessment record'}")
    return Response(pdf_report(lines), media_type="application/pdf", headers={"Content-Disposition": "attachment; filename=member-assessment-report.pdf"})


@router.get("/staff")
def list_staff(user: UserAccount = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    people = db.scalars(select(UserAccount).where(UserAccount.role.in_(["admin", "nurse", "doctor"])).order_by(UserAccount.role, UserAccount.username)).all()
    result = []
    for person in people:
        capacity = db.get(NurseCapacity, person.username) if person.role == "nurse" else None
        result.append({"username": person.username, "full_name": person.full_name, "role": person.role, "is_active": person.is_active, "created_at": person.created_at, "updated_at": person.updated_at, "capacity": capacity.daily_capacity if capacity else None, "available": capacity.is_available if capacity else None})
    return result


@router.post("/staff", status_code=201)
def create_staff(payload: StaffCreate, user: UserAccount = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    if db.get(UserAccount, payload.username):
        raise HTTPException(409, "Username already exists")
    now = now_utc()
    staff = UserAccount(username=payload.username, password_hash=auth.hash_password(payload.password), full_name=payload.full_name, role=payload.role, is_active=True, created_at=now, updated_at=now)
    db.add(staff)
    db.flush()  # user must exist before nurse_capacity references it
    if payload.role == "nurse":
        db.add(NurseCapacity(username=payload.username, daily_capacity=20, is_available=True, updated_by=user.username, updated_at=now))
    audit(db, user.username, "staff_created", metadata={"staff_username": payload.username, "role": payload.role})
    db.commit()
    return {"username": staff.username, "full_name": staff.full_name, "role": staff.role, "is_active": staff.is_active, "created_at": staff.created_at}


@router.patch("/staff/{username}")
def update_staff(username: str, payload: StaffUpdate, user: UserAccount = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    staff = db.get(UserAccount, username)
    if staff is None or staff.role not in {"admin", "nurse", "doctor"}:
        raise HTTPException(404, "Staff member not found")
    changes = payload.model_dump(exclude_unset=True)
    if username == user.username and changes.get("is_active") is False:
        raise HTTPException(422, "You cannot deactivate your own account")
    if changes.get("role") and changes["role"] != staff.role and staff.role == "admin":
        active_admins = db.scalar(select(func.count()).select_from(UserAccount).where(UserAccount.role == "admin", UserAccount.is_active.is_(True))) or 0
        if active_admins <= 1:
            raise HTTPException(409, "At least one active administrator must remain")
    if "password" in changes and changes["password"]:
        staff.password_hash = auth.hash_password(changes.pop("password"))
    for field in ("full_name", "role", "is_active"):
        if field in changes:
            setattr(staff, field, changes[field])
    staff.updated_at = now_utc()
    if staff.role == "nurse" and db.get(NurseCapacity, staff.username) is None:
        db.add(NurseCapacity(username=staff.username, daily_capacity=20, is_available=True, updated_by=user.username, updated_at=staff.updated_at))
    audit(db, user.username, "staff_updated", metadata={"staff_username": username, "changed_fields": sorted(changes)})
    db.commit()
    return {"username": staff.username, "full_name": staff.full_name, "role": staff.role, "is_active": staff.is_active, "updated_at": staff.updated_at}


@router.get("/nurse-capacity")
def list_nurse_capacity(user: UserAccount = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    nurses = db.scalars(select(UserAccount).where(UserAccount.role == "nurse").order_by(UserAccount.username)).all()
    result = []
    for nurse in nurses:
        cap = db.get(NurseCapacity, nurse.username)
        assigned = db.scalar(select(func.count()).select_from(PatientAssignment).where(PatientAssignment.nurse_username == nurse.username, PatientAssignment.status == "active")) or 0
        capacity = cap.daily_capacity if cap else 0
        result.append({"username": nurse.username, "full_name": nurse.full_name, "is_active": nurse.is_active, "daily_capacity": capacity, "assigned": assigned, "available_slots": max(0, capacity - assigned) if cap and cap.is_available and nurse.is_active else 0, "is_available": bool(cap and cap.is_available and nurse.is_active)})
    return result


@router.put("/nurse-capacity/{username}")
def update_nurse_capacity(username: str, payload: CapacityUpdate, user: UserAccount = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    nurse = db.get(UserAccount, username)
    if nurse is None or nurse.role != "nurse":
        raise HTTPException(404, "Nurse account not found")
    capacity = db.get(NurseCapacity, username)
    if capacity is None:
        capacity = NurseCapacity(username=username, daily_capacity=payload.daily_capacity, is_available=payload.is_available, updated_by=user.username, updated_at=now_utc())
        db.add(capacity)
    else:
        assigned = db.scalar(select(func.count()).select_from(PatientAssignment).where(PatientAssignment.nurse_username == username, PatientAssignment.status == "active")) or 0
        if payload.daily_capacity < assigned:
            raise HTTPException(409, "Capacity cannot be lower than the current active assignment count")
        capacity.daily_capacity = payload.daily_capacity
        capacity.is_available = payload.is_available
        capacity.updated_by = user.username
        capacity.updated_at = now_utc()
    audit(db, user.username, "nurse_capacity_changed", metadata={"nurse_username": username, "daily_capacity": payload.daily_capacity, "is_available": payload.is_available})
    db.commit()
    return {"username": username, "daily_capacity": capacity.daily_capacity, "is_available": capacity.is_available}


@router.get("/assignments")
def list_assignments(user: UserAccount = Depends(require_roles("admin", "nurse")), db: Session = Depends(get_db)):
    query = select(PatientAssignment).where(PatientAssignment.status == "active").order_by(PatientAssignment.assigned_at.desc())
    if user.role == "nurse":
        query = query.where(PatientAssignment.nurse_username == user.username)
    rows = db.scalars(query).all()
    return [{"assignment_id": row.assignment_id, "member": member_summary(db, require_member(db, row.member_id)), "nurse_username": row.nurse_username, "assigned_by": row.assigned_by, "status": row.status, "assignment_note": row.assignment_note, "assigned_at": row.assigned_at} for row in rows]


def assign_member(db: Session, member: ImportedMember, nurse: UserAccount, actor: str, note: str) -> PatientAssignment:
    cap = db.get(NurseCapacity, nurse.username)
    if not nurse.is_active or cap is None or not cap.is_available:
        raise HTTPException(409, "Nurse is not active and available")
    current = active_assignment(db, member.member_id)
    if current and current.nurse_username == nurse.username:
        raise HTTPException(409, "Member is already assigned to this nurse")
    assigned = db.scalar(select(func.count()).select_from(PatientAssignment).where(PatientAssignment.nurse_username == nurse.username, PatientAssignment.status == "active")) or 0
    if assigned >= cap.daily_capacity:
        raise HTTPException(409, "Nurse capacity is full")
    now = now_utc()
    if current:
        current.status = "reassigned"
        current.ended_at = now
    assignment = PatientAssignment(assignment_id=str(uuid4()), member_id=member.member_id, nurse_username=nurse.username, assigned_by=actor, status="active", assignment_note=note, assigned_at=now, ended_at=None)
    db.add(assignment)
    audit(db, actor, "nurse_assignment_created" if current is None else "nurse_assignment_reassigned", metadata={"member_id": member.member_id, "nurse_username": nurse.username, "previous_nurse": current.nurse_username if current else None})
    return assignment


@router.post("/members/{member_id}/assignment")
def create_assignment(member_id: str, payload: AssignmentInput, user: UserAccount = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    member = require_member(db, member_id)
    nurse = db.get(UserAccount, payload.nurse_username)
    if nurse is None or nurse.role != "nurse":
        raise HTTPException(422, "Select an existing nurse account")
    assignment = assign_member(db, member, nurse, user.username, payload.assignment_note)
    db.commit()
    return {"assignment_id": assignment.assignment_id, "member_id": member.member_id, "nurse_username": nurse.username, "status": assignment.status, "assigned_at": assignment.assigned_at}


@router.post("/assignments/auto")
def auto_assign(user: UserAccount = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    priority = {"clinical_review_required": 0, "processing_pending": 1, "insufficient_clinical_history": 2, "screening_required": 3}
    assessments = db.scalars(select(MemberAssessment).where(MemberAssessment.status.in_(ASSIGNABLE_ASSESSMENT_STATUSES))).all()
    unassigned = [item for item in assessments if active_assignment(db, item.member_id) is None]
    unassigned.sort(key=lambda item: (priority.get(item.status, 9), item.created_at, item.member_id))
    nurses = db.scalars(select(UserAccount).where(UserAccount.role == "nurse", UserAccount.is_active.is_(True))).all()
    capacities = []
    for nurse in nurses:
        cap = db.get(NurseCapacity, nurse.username)
        if cap and cap.is_available:
            count = db.scalar(select(func.count()).select_from(PatientAssignment).where(PatientAssignment.nurse_username == nurse.username, PatientAssignment.status == "active")) or 0
            capacities.append([nurse, cap.daily_capacity, count])
    created = []
    for assessment in unassigned:
        choices = [item for item in capacities if item[2] < item[1]]
        if not choices:
            break
        nurse, _, _ = min(choices, key=lambda item: (item[2] / max(1, item[1]), item[2], item[0].username))
        member = require_member(db, assessment.member_id)
        assignment = assign_member(db, member, nurse, user.username, "Automatically assigned by status priority and available capacity")
        capacities = [[item[0], item[1], item[2] + (1 if item[0].username == nurse.username else 0)] for item in capacities]
        created.append(assignment)
    db.commit()
    return {"assignments_created": len(created), "assignments": [{"assignment_id": item.assignment_id, "member_id": item.member_id, "nurse_username": item.nurse_username} for item in created]}


@router.post("/assignments/{assignment_id}/return")
def return_assignment(assignment_id: str, user: UserAccount = Depends(require_roles("admin", "nurse")), db: Session = Depends(get_db)):
    assignment = db.get(PatientAssignment, assignment_id)
    if assignment is None or assignment.status != "active":
        raise HTTPException(404, "Active assignment not found")
    if user.role == "nurse" and assignment.nurse_username != user.username:
        raise HTTPException(403, "Assignment is not in this nurse's workload")
    assignment.status = "returned"
    assignment.ended_at = now_utc()
    audit(db, user.username, "case_returned", metadata={"member_id": assignment.member_id, "assignment_id": assignment_id})
    db.commit()
    return {"assignment_id": assignment_id, "status": "returned", "ended_at": assignment.ended_at}


@router.get("/follow-ups")
def list_follow_ups(user: UserAccount = Depends(require_roles("admin", "nurse")), db: Session = Depends(get_db)):
    query = select(CareFollowUp).order_by(CareFollowUp.due_at)
    if user.role == "nurse":
        query = query.where(CareFollowUp.assigned_nurse == user.username)
    return [{"follow_up_id": item.follow_up_id, "member": member_summary(db, require_member(db, item.member_id)), "assigned_nurse": item.assigned_nurse, "due_at": item.due_at, "note": item.note, "status": item.status, "created_by": item.created_by, "completed_by": item.completed_by, "completed_at": item.completed_at} for item in db.scalars(query).all()]


@router.post("/members/{member_id}/follow-ups", status_code=201)
def create_follow_up(member_id: str, payload: FollowUpCreate, user: UserAccount = Depends(require_roles("admin", "nurse")), db: Session = Depends(get_db)):
    require_member(db, member_id)
    assignment = active_assignment(db, member_id)
    if user.role == "nurse" and (assignment is None or assignment.nurse_username != user.username):
        raise HTTPException(403, "Member is not assigned to this nurse")
    follow_up = CareFollowUp(follow_up_id=str(uuid4()), member_id=member_id, created_by=user.username, assigned_nurse=assignment.nurse_username if assignment else None, due_at=payload.due_at.astimezone(timezone.utc), note=payload.note, status="pending", completed_by=None, completed_at=None, created_at=now_utc())
    db.add(follow_up)
    audit(db, user.username, "follow_up_scheduled", metadata={"member_id": member_id, "follow_up_id": follow_up.follow_up_id})
    db.commit()
    return {"follow_up_id": follow_up.follow_up_id, "member_id": member_id, "assigned_nurse": follow_up.assigned_nurse, "due_at": follow_up.due_at, "note": follow_up.note, "status": follow_up.status}


@router.post("/follow-ups/{follow_up_id}/complete")
def complete_follow_up(follow_up_id: str, user: UserAccount = Depends(require_roles("admin", "nurse")), db: Session = Depends(get_db)):
    follow_up = db.get(CareFollowUp, follow_up_id)
    if follow_up is None or follow_up.status != "pending":
        raise HTTPException(404, "Pending follow-up not found")
    if user.role == "nurse" and follow_up.assigned_nurse != user.username:
        raise HTTPException(403, "Follow-up is not assigned to this nurse")
    follow_up.status = "completed"
    follow_up.completed_by = user.username
    follow_up.completed_at = now_utc()
    audit(db, user.username, "follow_up_completed", metadata={"member_id": follow_up.member_id, "follow_up_id": follow_up_id})
    db.commit()
    return {"follow_up_id": follow_up_id, "status": follow_up.status, "completed_by": follow_up.completed_by, "completed_at": follow_up.completed_at}


@router.get("/analytics")
def get_analytics(user: UserAccount = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    settings = db.get(OperationalAnalyticsSettings, 1)
    completed = db.scalar(select(func.count()).select_from(MemberAssessment).where(MemberAssessment.status == "successfully_assessed")) or 0
    if settings is None:
        return {"reviewed_cases": completed, "assumptions_configured": False, "nurse_hourly_cost": None, "manual_review_minutes": None, "minutes_saved_per_case": None, "estimated_hours_saved": None, "estimated_manual_review_cost": None, "estimated_assisted_review_cost": None, "estimated_labour_cost_reduction": None, "label": "Estimated operational savings"}
    else:
        hourly, manual, saved = settings.nurse_hourly_cost, settings.manual_review_minutes, settings.minutes_saved_per_case
    saved = min(saved, manual)
    hours_saved = completed * saved / 60
    manual_cost = completed * manual / 60 * hourly
    assisted_cost = completed * max(0, manual - saved) / 60 * hourly
    return {"reviewed_cases": completed, "assumptions_configured": True, "nurse_hourly_cost": hourly, "manual_review_minutes": manual, "minutes_saved_per_case": saved, "estimated_hours_saved": hours_saved, "estimated_manual_review_cost": manual_cost, "estimated_assisted_review_cost": assisted_cost, "estimated_labour_cost_reduction": manual_cost - assisted_cost, "label": "Estimated operational savings"}


@router.put("/analytics")
def update_analytics(payload: AnalyticsUpdate, user: UserAccount = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    settings = db.get(OperationalAnalyticsSettings, 1)
    if settings is None:
        settings = OperationalAnalyticsSettings(setting_id=1, nurse_hourly_cost=payload.nurse_hourly_cost, manual_review_minutes=payload.manual_review_minutes, minutes_saved_per_case=payload.minutes_saved_per_case, updated_by=user.username, updated_at=now_utc())
        db.add(settings)
    else:
        settings.nurse_hourly_cost = payload.nurse_hourly_cost
        settings.manual_review_minutes = payload.manual_review_minutes
        settings.minutes_saved_per_case = payload.minutes_saved_per_case
        settings.updated_by = user.username
        settings.updated_at = now_utc()
    audit(db, user.username, "operational_analytics_settings_changed", metadata={"nurse_hourly_cost": payload.nurse_hourly_cost, "manual_review_minutes": payload.manual_review_minutes, "minutes_saved_per_case": payload.minutes_saved_per_case})
    db.commit()
    return get_analytics(user, db)


@router.get("/audit")
def organization_audit(
    q: str | None = Query(default=None, max_length=128),
    event_type: str | None = Query(default=None, max_length=64),
    from_date: datetime | None = None,
    to_date: datetime | None = None,
    offset: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    user: UserAccount = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    query = select(AuditEvent, UserAccount.role).join(UserAccount, UserAccount.username == AuditEvent.actor)
    if event_type:
        query = query.where(AuditEvent.event_type == event_type)
    if from_date:
        query = query.where(AuditEvent.event_at >= from_date)
    if to_date:
        query = query.where(AuditEvent.event_at <= to_date)
    if q:
        query = query.where((AuditEvent.actor.ilike(f"%{q}%")) | (AuditEvent.event_type.ilike(f"%{q}%")))
    count = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.execute(query.order_by(AuditEvent.event_at.desc()).offset(offset).limit(limit)).all()
    items = [{"event_id": event.event_id, "timestamp": event.event_at, "user": event.actor, "role": role, "action": event.event_type, "record_id": event.event_metadata.get("member_id") or event.event_metadata.get("job_id") or event.run_id, "status": event.outcome, "metadata": event.event_metadata} for event, role in rows]
    return {"items": items, "offset": offset, "limit": limit, "total": count}


@router.get("/audit.csv")
def export_audit_csv(user: UserAccount = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["Timestamp", "User", "Role", "Action", "Record ID", "Status", "Metadata"])
    rows = db.execute(select(AuditEvent, UserAccount.role).join(UserAccount, UserAccount.username == AuditEvent.actor).order_by(AuditEvent.event_at.desc()).limit(10000)).all()
    for event, role in rows:
        record_id = event.event_metadata.get("member_id") or event.event_metadata.get("job_id") or event.run_id or ""
        writer.writerow([event.event_at.isoformat(), event.actor, role, event.event_type, record_id, event.outcome, str(event.event_metadata)])
    return StreamingResponse(iter([output.getvalue()]), media_type="text/csv", headers={"Content-Disposition": "attachment; filename=predictmed-audit.csv"})
