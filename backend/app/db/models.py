from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, Float, ForeignKey, Index, Integer, JSON, LargeBinary, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


class PatientRecord(Base):
    __tablename__ = "patients"

    member_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    gender: Mapped[int] = mapped_column(Integer, nullable=False)
    age: Mapped[int] = mapped_column(Integer, nullable=False)
    sbp: Mapped[float | None] = mapped_column("SBP", Float)
    bmi: Mapped[float | None] = mapped_column("BMI", Float)
    hb: Mapped[float | None] = mapped_column("Hb", Float)
    alb: Mapped[float | None] = mapped_column("Alb", Float)
    cr: Mapped[float] = mapped_column("Cr", Float, nullable=False)
    upcr: Mapped[float | None] = mapped_column("UPCR", Float)
    hypertension: Mapped[int] = mapped_column(Integer, nullable=False)
    prevalence_cvd: Mapped[int] = mapped_column("prevalence of CVD", Integer, nullable=False)
    diabetes: Mapped[int] = mapped_column(Integer, nullable=False)
    use_raasi: Mapped[int] = mapped_column("use of RAASi", Integer, nullable=False)
    use_ccb: Mapped[int] = mapped_column("use of CCB", Integer, nullable=False)
    use_diuretics: Mapped[int] = mapped_column("use of diuretics", Integer, nullable=False)
    urinary_occult_blood: Mapped[float | None] = mapped_column("urinary occult blood", Float)
    history: Mapped[list["PatientHistoryRecord"]] = relationship(back_populates="patient", cascade="all, delete-orphan")


class PatientHistoryRecord(Base):
    __tablename__ = "patient_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    member_key: Mapped[str] = mapped_column(ForeignKey("patients.member_key", ondelete="CASCADE"), index=True)
    visit_month: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    egfr: Mapped[float] = mapped_column(Float, nullable=False)
    equation_evidence: Mapped[str] = mapped_column(String(255), nullable=False)
    patient: Mapped[PatientRecord] = relationship(back_populates="history")


class UserAccount(Base):
    __tablename__ = "users"

    username: Mapped[str] = mapped_column(String(64), primary_key=True)
    password_hash: Mapped[str] = mapped_column(String(256), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False, default="analyst")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1")
    full_name: Mapped[str | None] = mapped_column(String(128))
    created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ImportJob(Base):
    __tablename__ = "import_jobs"
    __table_args__ = (Index("ix_import_jobs_uploaded_at", "uploaded_at"),)

    job_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    file_type: Mapped[str] = mapped_column(String(16), nullable=False)
    data_source: Mapped[str] = mapped_column(String(128), nullable=False)
    uploaded_by: Mapped[str] = mapped_column(ForeignKey("users.username", ondelete="RESTRICT"), nullable=False)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="mapping_required")
    file_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    raw_file: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    detected_columns: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    mapping: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    row_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    valid_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    invalid_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duplicate_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    unique_members_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    processed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    errors: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    created_member_ids: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    processing_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    processing_completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[float | None] = mapped_column(Float)


class ImportedMember(Base):
    __tablename__ = "organization_members"
    __table_args__ = (Index("ix_org_members_updated", "updated_at"),)

    member_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    external_member_id: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    demographics: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    insurance: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    medical_history: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    medication_info: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    provider_name: Mapped[str | None] = mapped_column(String(128))
    source_name: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ImportRecord(Base):
    __tablename__ = "import_records"
    __table_args__ = (
        UniqueConstraint("record_fingerprint", name="uq_import_record_fingerprint"),
        Index("ix_import_records_job_row", "job_id", "row_number"),
    )

    import_record_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("import_jobs.job_id", ondelete="CASCADE"), nullable=False)
    row_number: Mapped[int] = mapped_column(Integer, nullable=False)
    member_id: Mapped[str | None] = mapped_column(ForeignKey("organization_members.member_id", ondelete="SET NULL"))
    record_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    mapped_data: Mapped[dict] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    error_details: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ImportedClinicalRecord(Base):
    __tablename__ = "organization_clinical_records"
    __table_args__ = (
        UniqueConstraint("record_fingerprint", name="uq_org_record_fingerprint"),
        Index("ix_org_records_member_observed", "member_id", "observed_at"),
    )

    record_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    member_id: Mapped[str] = mapped_column(ForeignKey("organization_members.member_id", ondelete="CASCADE"), nullable=False)
    import_job_id: Mapped[str] = mapped_column(ForeignKey("import_jobs.job_id", ondelete="RESTRICT"), nullable=False)
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    field_name: Mapped[str] = mapped_column(String(64), nullable=False)
    value: Mapped[dict] = mapped_column(JSON, nullable=False)
    unit: Mapped[str | None] = mapped_column(String(64))
    observed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    source_column: Mapped[str] = mapped_column(String(128), nullable=False)
    provenance: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    record_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class MemberAssessment(Base):
    __tablename__ = "member_assessments"
    __table_args__ = (Index("ix_assessments_status_updated", "status", "updated_at"),)

    assessment_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    member_id: Mapped[str] = mapped_column(ForeignKey("organization_members.member_id", ondelete="CASCADE"), nullable=False, unique=True)
    status: Mapped[str] = mapped_column(String(40), nullable=False)
    reason: Mapped[str] = mapped_column(String(512), nullable=False)
    next_action: Mapped[str] = mapped_column(String(512), nullable=False)
    provider_name: Mapped[str | None] = mapped_column(String(128))
    reviewer_username: Mapped[str | None] = mapped_column(ForeignKey("users.username", ondelete="SET NULL"))
    last_assessed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class AssessmentHistory(Base):
    __tablename__ = "assessment_history"
    __table_args__ = (Index("ix_assessment_history_assessment_time", "assessment_id", "changed_at"),)

    history_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    assessment_id: Mapped[str] = mapped_column(ForeignKey("member_assessments.assessment_id", ondelete="CASCADE"), nullable=False)
    actor_username: Mapped[str] = mapped_column(ForeignKey("users.username", ondelete="RESTRICT"), nullable=False)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    old_status: Mapped[str | None] = mapped_column(String(40))
    new_status: Mapped[str] = mapped_column(String(40), nullable=False)
    reason: Mapped[str] = mapped_column(String(512), nullable=False)
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class NurseCapacity(Base):
    __tablename__ = "nurse_capacity"

    username: Mapped[str] = mapped_column(ForeignKey("users.username", ondelete="CASCADE"), primary_key=True)
    daily_capacity: Mapped[int] = mapped_column(Integer, nullable=False, default=20)
    is_available: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    updated_by: Mapped[str] = mapped_column(ForeignKey("users.username", ondelete="RESTRICT"), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class PatientAssignment(Base):
    __tablename__ = "patient_assignments"
    __table_args__ = (
        Index("ix_assignments_nurse_status", "nurse_username", "status"),
        Index("ix_assignments_member_time", "member_id", "assigned_at"),
    )

    assignment_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    member_id: Mapped[str] = mapped_column(ForeignKey("organization_members.member_id", ondelete="CASCADE"), nullable=False)
    nurse_username: Mapped[str] = mapped_column(ForeignKey("users.username", ondelete="RESTRICT"), nullable=False)
    assigned_by: Mapped[str] = mapped_column(ForeignKey("users.username", ondelete="RESTRICT"), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    assignment_note: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    assigned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CareFollowUp(Base):
    __tablename__ = "care_follow_ups"
    __table_args__ = (Index("ix_followups_status_due", "status", "due_at"),)

    follow_up_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    member_id: Mapped[str] = mapped_column(ForeignKey("organization_members.member_id", ondelete="CASCADE"), nullable=False)
    created_by: Mapped[str] = mapped_column(ForeignKey("users.username", ondelete="RESTRICT"), nullable=False)
    assigned_nurse: Mapped[str | None] = mapped_column(ForeignKey("users.username", ondelete="SET NULL"))
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    note: Mapped[str] = mapped_column(String(512), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    completed_by: Mapped[str | None] = mapped_column(ForeignKey("users.username", ondelete="SET NULL"))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class OperationalAnalyticsSettings(Base):
    __tablename__ = "operational_analytics_settings"

    setting_id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    nurse_hourly_cost: Mapped[float] = mapped_column(Float, nullable=False, default=35)
    manual_review_minutes: Mapped[float] = mapped_column(Float, nullable=False, default=30)
    minutes_saved_per_case: Mapped[float] = mapped_column(Float, nullable=False, default=0)
    updated_by: Mapped[str] = mapped_column(ForeignKey("users.username", ondelete="RESTRICT"), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class DataSource(Base):
    __tablename__ = "data_sources"

    source_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    base_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    encrypted_credentials: Mapped[bytes | None] = mapped_column(LargeBinary)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_status: Mapped[str] = mapped_column(String(32), nullable=False, default="not_checked")
    last_error: Mapped[str | None] = mapped_column(String(512))
    created_by: Mapped[str] = mapped_column(ForeignKey("users.username", ondelete="RESTRICT"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class SyncSchedule(Base):
    __tablename__ = "sync_schedules"

    schedule_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    source_id: Mapped[str] = mapped_column(ForeignKey("data_sources.source_id", ondelete="CASCADE"), nullable=False)
    frequency: Mapped[str] = mapped_column(String(16), nullable=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    next_run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_status: Mapped[str] = mapped_column(String(24), nullable=False, default="scheduled")
    last_error: Mapped[str | None] = mapped_column(String(512))
    consecutive_failures: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_by: Mapped[str] = mapped_column(ForeignKey("users.username", ondelete="RESTRICT"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class SyncExecution(Base):
    __tablename__ = "sync_executions"
    __table_args__ = (Index("ix_sync_executions_schedule_started", "schedule_id", "started_at"),)

    execution_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    schedule_id: Mapped[str] = mapped_column(ForeignKey("sync_schedules.schedule_id", ondelete="CASCADE"), nullable=False)
    source_id: Mapped[str] = mapped_column(ForeignKey("data_sources.source_id", ondelete="CASCADE"), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    records_received: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    records_processed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_message: Mapped[str | None] = mapped_column(String(512))


class OrchestrationRun(Base):
    __tablename__ = "orchestration_runs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('running', 'completed', 'partial', 'failed')",
            name="ck_orchestration_runs_status",
        ),
        Index("ix_orchestration_runs_requester_created", "requesting_user", "created_at"),
    )

    run_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    requesting_user: Mapped[str] = mapped_column(
        String(64), ForeignKey("users.username", ondelete="RESTRICT"), nullable=False
    )
    task_type: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="running")
    requested_components: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[float | None] = mapped_column(Float)
    error_summary: Mapped[str | None] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class AgentExecution(Base):
    __tablename__ = "agent_executions"
    __table_args__ = (
        CheckConstraint(
            "status IN ('running', 'success', 'failed', 'skipped')",
            name="ck_agent_executions_status",
        ),
        UniqueConstraint("run_id", "component_name", name="uq_agent_execution_component_per_run"),
        Index("ix_agent_executions_run_started", "run_id", "started_at"),
    )

    execution_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    run_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("orchestration_runs.run_id", ondelete="CASCADE"), nullable=False
    )
    component_name: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="running")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[float] = mapped_column(Float, nullable=False, default=0)
    output_summary: Mapped[dict | None] = mapped_column(JSON)
    error_summary: Mapped[str | None] = mapped_column(String(128))


class AuditEvent(Base):
    __tablename__ = "audit_events"
    __table_args__ = (
        Index("ix_audit_events_run_time", "run_id", "event_at"),
        Index("ix_audit_events_actor_time", "actor", "event_at"),
    )

    event_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    actor: Mapped[str] = mapped_column(
        String(64), ForeignKey("users.username", ondelete="RESTRICT"), nullable=False
    )
    run_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("orchestration_runs.run_id", ondelete="SET NULL")
    )
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    event_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    event_metadata: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    outcome: Mapped[str] = mapped_column(String(16), nullable=False)
