from sqlalchemy import Float, ForeignKey, Integer, String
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
