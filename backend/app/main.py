
import logging
import asyncio
import os
from pathlib import Path
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import OperationalError, ProgrammingError

from app.api.datasets import router as datasets_router
from app.api.auth import router as auth_router
from app.api.agents import router as agents_router
from app.api.admin_imports import router as admin_imports_router
from app.api.admin_operations import router as admin_operations_router
from app.api.ai_transparency import router as ai_transparency_router
from app.api.assistant import router as assistant_router
from app.api.data_sources import router as data_sources_router, synchronization_loop
from app.api.health import router as health_router
from app.api.patients import router as patients_router
from app.api.predictions import router as predictions_router
from app.api.workspace import router as workspace_router
from app.services.research_prediction import ResearchPredictionService

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("predictmed")


@asynccontextmanager
async def lifespan(application: FastAPI):
    service = ResearchPredictionService()
    try:
        service.initialize()
    except Exception:
        logger.exception("Research prediction service could not be initialized")
        service = None
    application.state.research_prediction_service = service
    scheduler_task = asyncio.create_task(synchronization_loop())
    try:
        yield
    finally:
        scheduler_task.cancel()
        try:
            await scheduler_task
        except asyncio.CancelledError:
            pass

app = FastAPI(
    title="PredictMed API",
    description=(
        "PredictMed API. Research predictions are limited to verified synthetic fixtures "
        "and are not clinically validated."
    ),
    version="1.0.0",
    lifespan=lifespan,
)


@app.exception_handler(OperationalError)
@app.exception_handler(ProgrammingError)
async def database_unavailable(request: Request, exc: Exception):
    logger.error("Database operation failed: %s", type(exc).__name__)
    return JSONResponse(status_code=503, content={"detail": "Database unavailable or schema not migrated."})


FRONTEND_ROOT = Path(__file__).resolve().parents[2] / "frontend" / "PredictMed_Frontend" / "dist"
SERVE_FRONTEND = os.environ.get("PREDICTMED_SERVE_FRONTEND") == "1"
if SERVE_FRONTEND and not (FRONTEND_ROOT / "index.html").is_file():
    raise RuntimeError("Built frontend is missing; run npm run build first")


@app.get("/", tags=["system"], response_model=None)
async def root() -> dict[str, str]:
    if SERVE_FRONTEND:
        return FileResponse(FRONTEND_ROOT / "index.html", headers={"Cache-Control": "no-cache"})
    logger.info("Root endpoint requested")
    return {
        "project": "PredictMed",
        "message": "Backend is running",
        "version": "1.0.0",
    }


app.include_router(health_router, prefix="/api/v1")
app.include_router(auth_router, prefix="/api/v1")
app.include_router(agents_router, prefix="/api/v1")
app.include_router(admin_imports_router, prefix="/api/v1")
app.include_router(admin_operations_router, prefix="/api/v1")
app.include_router(ai_transparency_router, prefix="/api/v1")
app.include_router(assistant_router, prefix="/api/v1")
app.include_router(data_sources_router, prefix="/api/v1")
app.include_router(datasets_router, prefix="/api/v1")
app.include_router(patients_router, prefix="/api/v1")
app.include_router(predictions_router, prefix="/api/v1")
app.include_router(workspace_router, prefix="/api/v1")


# The React build and API share one HTTPS origin. Register after all API routes.
if SERVE_FRONTEND:
    app.mount("/", StaticFiles(directory=FRONTEND_ROOT, html=True), name="frontend")
