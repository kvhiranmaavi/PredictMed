from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

AssessmentStatus = Literal[
    "successfully_assessed",
    "screening_required",
    "insufficient_clinical_history",
    "clinical_review_required",
    "outside_assessment_eligibility",
    "processing_pending",
]
AdminRole = Literal["admin", "nurse", "doctor"]


class ImportUploadResponse(BaseModel):
    job_id: str
    file_name: str
    file_type: str
    status: str
    row_count: int
    detected_columns: list[str]
    suggested_mapping: dict[str, str]


class ImportMappingInput(BaseModel):
    mapping: dict[str, str] = Field(max_length=40)


class ImportValidationResponse(BaseModel):
    job_id: str
    status: str
    row_count: int
    valid_count: int
    invalid_count: int
    duplicate_count: int
    unique_members_count: int
    errors: list[dict]
    preview: list[dict]


class ImportJobRecord(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    job_id: str
    file_name: str
    file_type: str
    data_source: str
    uploaded_by: str
    uploaded_at: datetime
    status: str
    row_count: int
    valid_count: int
    invalid_count: int
    duplicate_count: int
    unique_members_count: int
    processed_count: int
    failed_count: int
    processing_started_at: datetime | None
    processing_completed_at: datetime | None
    duration_ms: float | None


class ImportedMemberRecord(BaseModel):
    member_id: str
    external_member_id: str
    demographics: dict
    insurance: dict
    provider_name: str | None
    created_at: datetime
    updated_at: datetime
    assessment: dict | None = None
    assignment: dict | None = None


class AssessmentUpdate(BaseModel):
    status: AssessmentStatus
    reason: str = Field(min_length=2, max_length=512)
    next_action: str = Field(min_length=2, max_length=512)
    reviewer_username: str | None = Field(default=None, max_length=64)
    provider_name: str | None = Field(default=None, max_length=128)


class StaffCreate(BaseModel):
    username: str = Field(min_length=3, max_length=64, pattern=r"^[A-Za-z0-9_.@-]+$")
    password: str = Field(min_length=12, max_length=256)
    full_name: str = Field(min_length=1, max_length=128)
    role: AdminRole


class StaffUpdate(BaseModel):
    full_name: str | None = Field(default=None, max_length=128)
    role: AdminRole | None = None
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=12, max_length=256)


class CapacityUpdate(BaseModel):
    daily_capacity: int = Field(ge=0, le=500)
    is_available: bool


class AssignmentInput(BaseModel):
    nurse_username: str = Field(min_length=3, max_length=64)
    assignment_note: str = Field(default="", max_length=512)


class FollowUpCreate(BaseModel):
    due_at: datetime
    note: str = Field(min_length=2, max_length=512)

    @model_validator(mode="after")
    def due_date_is_timezone_aware(self):
        if self.due_at.tzinfo is None:
            raise ValueError("Follow-up due date must include a timezone")
        return self


class AnalyticsUpdate(BaseModel):
    nurse_hourly_cost: float = Field(ge=0, le=100000)
    manual_review_minutes: float = Field(gt=0, le=1440)
    minutes_saved_per_case: float = Field(ge=0, le=1440)

    @model_validator(mode="after")
    def saved_time_cannot_exceed_manual_review(self):
        if self.minutes_saved_per_case > self.manual_review_minutes:
            raise ValueError("Time saved per case cannot exceed manual review duration")
        return self


class DataSourceCreate(BaseModel):
    name: str = Field(min_length=2, max_length=128)
    base_url: str = Field(min_length=10, max_length=2048)
    bearer_token: str | None = Field(default=None, max_length=4096)


class ScheduleCreate(BaseModel):
    frequency: Literal["hourly", "daily", "weekly"]

