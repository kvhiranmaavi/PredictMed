"""Authenticated endpoint for deterministic, grounded assistant answers."""

import logging

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.auth import current_user
from app.db import get_db
from app.db.models import UserAccount
from app.schemas.assistant import AssistantChatRequest, AssistantChatResponse
from app.services.assistant_service import AssistantContextNotFound, GroundedAssistantService

logger = logging.getLogger("predictmed.api.assistant")
router = APIRouter(prefix="/assistant", tags=["virtual assistant"])


@router.post(
    "/chat",
    response_model=AssistantChatResponse,
    summary="Answer from PredictMed knowledge and authorized backend context",
    description=(
        "Uses deterministic knowledge rules, the backend PatientService, or authorized "
        "persisted run summaries. It does not call an LLM or accept browser-supplied patient data."
    ),
)
def assistant_chat(
    payload: AssistantChatRequest,
    user: UserAccount = Depends(current_user),
    db: Session = Depends(get_db),
) -> AssistantChatResponse:
    if payload.patient_id and user.role not in {"admin", "doctor"}:
        raise HTTPException(403, "Patient context is not available for this role")
    try:
        return GroundedAssistantService().answer(payload, user, db)
    except AssistantContextNotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(403, "Context is not available for this role") from exc
    except SQLAlchemyError as exc:
        logger.error("Assistant context retrieval failed error_type=%s", type(exc).__name__)
        raise HTTPException(503, "Assistant context is unavailable") from exc
    except (FileNotFoundError, ValueError, RuntimeError) as exc:
        logger.error("Assistant response generation failed error_type=%s", type(exc).__name__)
        raise HTTPException(503, "Assistant response is unavailable") from exc
