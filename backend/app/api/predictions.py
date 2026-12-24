import logging

from fastapi import APIRouter, Depends, HTTPException, Request

from app.api.auth import require_roles
from app.db.models import UserAccount
from app.schemas.prediction import ResearchPredictionRequest, ResearchPredictionResponse
from app.services.research_prediction import ResearchPredictionService

logger = logging.getLogger("predictmed.api.predictions")
router = APIRouter(prefix="/predictions", tags=["research predictions"])


def prediction_service(request: Request) -> ResearchPredictionService:
    service = getattr(request.app.state, "research_prediction_service", None)
    if service is None or not service.ready:
        raise HTTPException(503, "Research prediction service is unavailable")
    return service


@router.post(
    "/research",
    response_model=ResearchPredictionResponse,
    summary="Score one verified synthetic research fixture",
    description=(
        "Returns the frozen model's 12-month research risk for one of the twelve "
        "B000–B011 synthetic fixtures. This route does not score live or database "
        "patient records and is not clinically validated."
    ),
)
def predict_research_fixture(
    payload: ResearchPredictionRequest,
    _user: UserAccount = Depends(require_roles("admin", "doctor")),
    service: ResearchPredictionService = Depends(prediction_service),
) -> ResearchPredictionResponse:
    try:
        result = service.get_fixture_prediction(payload.member_key)
    except KeyError as exc:
        raise HTTPException(404, "Research fixture not found") from exc
    except RuntimeError as exc:
        logger.exception("Research fixture inference failed")
        raise HTTPException(503, "Research inference is unavailable") from exc
    return ResearchPredictionResponse(**result)
