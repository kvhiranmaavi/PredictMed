from sqlalchemy import (JSON, Float, ForeignKey, ForeignKeyConstraint, Index,
                        Integer, String, UniqueConstraint)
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

class DetectionImport(Base):
    """Immutable manifest-addressed synthetic dataset import."""
    __tablename__ = "detection_imports"

    manifest_sha256: Mapped[str] = mapped_column(String(64), primary_key=True)
    canonical_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    schema_version: Mapped[str] = mapped_column(String(32), nullable=False)
    patient_count: Mapped[int] = mapped_column(Integer, nullable=False)
    event_count: Mapped[int] = mapped_column(Integer, nullable=False)


class DetectionPatientBundle(Base):
    """Lossless canonical ledger, scoped to one import and string member key.

    Not a legacy PatientRecord: those rows require baseline covariates absent
    in some canonical patients. No fabricated baseline or implicit ID join.
    """
    __tablename__ = "detection_patient_bundles"

    manifest_sha256: Mapped[str] = mapped_column(
        ForeignKey("detection_imports.manifest_sha256"), primary_key=True
    )
    member_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    bundle_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    bundle: Mapped[dict] = mapped_column(JSON, nullable=False)

class DetectionAssessmentRun(Base):
    """One auditable synthetic assessment request and its unchanged response."""
    __tablename__ = "detection_assessments"
    __table_args__ = (
        ForeignKeyConstraint(["manifest_sha256", "member_key"],
                             ["detection_patient_bundles.manifest_sha256",
                              "detection_patient_bundles.member_key"]),
        UniqueConstraint("requested_by", "request_id", name="uq_detection_actor_request"),
        Index("ix_detection_patient_cutoff", "manifest_sha256", "member_key", "as_of_utc", "recorded_at"),
    )

    run_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    manifest_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    member_key: Mapped[str] = mapped_column(String(64), nullable=False)
    requested_by: Mapped[str] = mapped_column(ForeignKey("users.username"), nullable=False)
    request_id: Mapped[str] = mapped_column(String(100), nullable=False)
    request_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    bundle_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    assessment_id: Mapped[str] = mapped_column(String(64), nullable=False)
    as_of_utc: Mapped[str] = mapped_column(String(40), nullable=False)
    recorded_at: Mapped[str] = mapped_column(String(40), nullable=False)
    trigger: Mapped[str] = mapped_column(String(32), nullable=False)
    trigger_event_id: Mapped[str | None] = mapped_column(String(255))
    snapshot_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    rule_version: Mapped[str] = mapped_column(String(128), nullable=False)
    response_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    response: Mapped[dict] = mapped_column(JSON, nullable=False)

# Register Phase 3 models for Alembic and existing metadata-based test setup.
from app.db import research_prediction_models  # noqa: E402,F401
