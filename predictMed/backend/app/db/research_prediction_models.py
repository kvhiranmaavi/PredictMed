"""Independent Phase 3 research storage models, registered by app.db.models."""
from sqlalchemy import JSON, Float, ForeignKey, ForeignKeyConstraint, LargeBinary, String, Index
from sqlalchemy.orm import Mapped, mapped_column
from app.db import Base


class StageCRuntimeArtifact(Base):
    __tablename__ = "stage_c_runtime_artifacts"
    manifest_sha256: Mapped[str] = mapped_column(ForeignKey("detection_imports.manifest_sha256"), primary_key=True)
    relative_path: Mapped[str] = mapped_column(String(128), primary_key=True)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    content: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)


class ResearchPredictionRun(Base):
    __tablename__ = "research_prediction_runs"
    run_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    manifest_sha256: Mapped[str] = mapped_column(ForeignKey("detection_imports.manifest_sha256"), nullable=False)
    model_profile: Mapped[str] = mapped_column(String(64), nullable=False)
    recorded_at: Mapped[str] = mapped_column(String(40), nullable=False)
    summary_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    summary: Mapped[dict] = mapped_column(JSON, nullable=False)
    reassessments_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    reassessments: Mapped[list] = mapped_column(JSON, nullable=False)


class ResearchPredictionRecord(Base):
    __tablename__ = "research_prediction_records"
    __table_args__ = (
        ForeignKeyConstraint(["manifest_sha256", "member_key"],
                             ["detection_patient_bundles.manifest_sha256",
                              "detection_patient_bundles.member_key"]),
        Index("ix_research_prediction_member", "member_key", "run_id"),
    )
    run_id: Mapped[str] = mapped_column(ForeignKey("research_prediction_runs.run_id"), primary_key=True)
    member_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    manifest_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    assessment_id: Mapped[str] = mapped_column(String(64), nullable=False)
    snapshot_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    bundle_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(64), nullable=False)
    risk_12m: Mapped[float | None] = mapped_column(Float, nullable=True)
    detail_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    detail: Mapped[dict] = mapped_column(JSON, nullable=False)
