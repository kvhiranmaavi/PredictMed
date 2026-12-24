from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ResearchPredictionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    member_key: str = Field(
        pattern=r"^B0(?:0[0-9]|1[01])$",
        description="Synthetic research fixture ID (B000 through B011).",
        examples=["B000"],
    )


class ResearchPredictionResponse(BaseModel):
    member_key: str
    eligibility: Literal["research_scored"]
    as_of: date
    risk_12m: float = Field(ge=0, le=1)
    survival_at_12m: float = Field(ge=0, le=1)
    prediction_window: str
    computed_at: datetime
    synthetic_fixture: Literal[True]
    research_only: Literal[True]
    not_clinically_validated: Literal[True]
