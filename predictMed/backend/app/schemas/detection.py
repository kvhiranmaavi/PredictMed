"""Public request body. Patient ledger, policy, actor and engine are server-owned."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

TIMESTAMP_PATTERN = r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})$"


class AssessmentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    request_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,100}$")
    as_of_at: str = Field(pattern=TIMESTAMP_PATTERN, max_length=64)
    trigger: Literal["manual", "record_changed", "scheduled_reassessment"] = "manual"
    trigger_event_id: str | None = Field(default=None, min_length=1, max_length=255)

    @model_validator(mode="after")
    def trigger_contract(self):
        if (self.trigger == "record_changed") != (self.trigger_event_id is not None):
            raise ValueError("Only record_changed requires a trigger_event_id")
        return self
