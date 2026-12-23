
from fastapi import APIRouter, HTTPException

from app.schemas.dataset import DatasetSummary
from app.services.dataset_service import DatasetServiceError, get_dataset_summary

router = APIRouter(prefix="/datasets", tags=["datasets"])


@router.get("/summary", response_model=DatasetSummary)
def dataset_summary() -> DatasetSummary:
    try:
        return DatasetSummary(**get_dataset_summary())
    except DatasetServiceError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
