import logging

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from sqlalchemy import inspect
from sqlalchemy.exc import SQLAlchemyError

from app.db import Base, engine
from app.core.config import DATASET_DIR

logger = logging.getLogger("predictmed.api.health")
router = APIRouter(tags=["health"])


@router.get("/health")
async def health() -> dict[str, str]:
    """Liveness only; use /ready to diagnose dependencies."""
    return {"status": "healthy", "service": "PredictMed Backend"}


@router.get("/ready")
def readiness(request: Request):
    database = "not_configured"
    if engine is not None:
        try:
            tables = set(inspect(engine).get_table_names())
            database = "ready" if set(Base.metadata.tables) <= tables else "migration_required"
        except SQLAlchemyError:
            database = "unreachable"
    research = getattr(request.app.state, "research_prediction_service", None)
    model_ready = bool(research and research.ready)
    csv_available = all((DATASET_DIR / "clinical" / name).is_file() for name in ("baseline.csv", "history.csv"))
    return JSONResponse(status_code=200 if database == "ready" else 503, content={
        "status": "ready" if database == "ready" else "not_ready",
        "database": database,
        "research_model": "ready" if model_ready else "unavailable",
        "research_csv_files": "present" if csv_available else "missing",
        "live_clinical_inference": "unavailable",
    })
