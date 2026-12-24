
import logging

from fastapi import FastAPI

from app.api.datasets import router as datasets_router
from app.api.agents import router as detection_router
from app.api.predictions import router as predictions_router
from app.api.auth import router as auth_router
from app.api.health import router as health_router
from app.api.patients import router as patients_router

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("predictmed")

app = FastAPI(
    title="PredictMed API",
    description="End-to-End Agentic CKD Prediction and Care Management System",
    version="1.0.0",
)


@app.get("/", tags=["system"])
async def root() -> dict[str, str]:
    logger.info("Root endpoint requested")
    return {
        "project": "PredictMed",
        "message": "Backend is running",
        "version": "1.0.0",
    }


app.include_router(health_router, prefix="/api/v1")
app.include_router(auth_router, prefix="/api/v1")
app.include_router(datasets_router, prefix="/api/v1")
app.include_router(patients_router, prefix="/api/v1")
app.include_router(detection_router, prefix="/api/v1")
app.include_router(predictions_router, prefix="/api/v1")
