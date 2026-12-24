from typing import Literal

from pydantic import BaseModel


class WorkspaceUser(BaseModel):
    username: str
    role: Literal["admin", "doctor", "nurse", "analyst"]


class WorkspaceHistory(BaseModel):
    visit_month: int
    egfr: float
    equation_evidence: str


class WorkspaceMember(BaseModel):
    member_key: str
    gender: int
    age: int
    baseline: dict[str, int | float | None]
    history: list[WorkspaceHistory]
    risk_12m: None = None
    prediction_status: Literal["No eligible clinical prediction available."]


class WorkspaceCoverage(BaseModel):
    baseline_patients: int | None
    history_observations: int | None
    clinical_predictions_available: int = 0


class WorkspaceResponse(BaseModel):
    mode: Literal["backend_read_only"]
    user: WorkspaceUser
    coverage: WorkspaceCoverage
    research_cohort_status: Literal["available", "unavailable"]
    individual_records_available: bool
    members: list[WorkspaceMember]
    unavailable_workflows: list[str]
