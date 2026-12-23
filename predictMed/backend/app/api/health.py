import logging

from fastapi import APIRouter

logger = logging.getLogger("predictmed.api.health")
router = APIRouter(tags=["health"])


@router.get("/health")
async def health() -> dict[str, str]:
    logger.info("Health check requested")
    return {"status": "healthy", "service": "PredictMed Backend"}
