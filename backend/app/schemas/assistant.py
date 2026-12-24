"""Request and response contracts for the grounded Virtual Agent."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class AssistantHistoryTurn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=1000)


class AssistantChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str = Field(min_length=1, max_length=1000)
    history: list[AssistantHistoryTurn] = Field(default_factory=list, max_length=10)
    patient_id: str | None = Field(default=None, min_length=1, max_length=64)
    run_id: str | None = Field(default=None, min_length=1, max_length=36)

    @field_validator("message")
    @classmethod
    def nonblank_message(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Message must not be blank")
        return value

    @field_validator("patient_id", "run_id")
    @classmethod
    def strip_reference(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("Context identifier must not be blank")
        return value

    @model_validator(mode="after")
    def one_context_only(self):
        if self.patient_id and self.run_id:
            raise ValueError("Select either a patient or an orchestration run")
        return self


class AssistantChatResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reply: str = Field(min_length=1, max_length=12000)
    scope: Literal["education", "patient", "run"]
    sources: list[str]
    limitations: list[str]
    run_id: str | None = None
    research_only: Literal[True] = True
    not_clinically_validated: Literal[True] = True
