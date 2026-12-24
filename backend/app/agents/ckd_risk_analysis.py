"""Typed adapter to the existing research model service; never loads artifacts."""

from typing import TYPE_CHECKING

from app.schemas.agents import CKDRiskAnalysisOutput
from app.schemas.prediction import ResearchPredictionResponse

if TYPE_CHECKING:
    from app.services.research_prediction import ResearchPredictionService

RESEARCH_FIXTURES = {f"B{i:03d}" for i in range(12)}


class CKDRiskAnalysisAgent:
    """Expose cached research scores while refusing clinical-record scoring."""

    def __init__(self, research_service: "ResearchPredictionService | None") -> None:
        self.research_service = research_service

    def score_research_fixture(self, member_key: str) -> ResearchPredictionResponse:
        if member_key not in RESEARCH_FIXTURES:
            raise ValueError("Only authorized synthetic research fixtures are supported")
        if self.research_service is None or not self.research_service.ready:
            raise RuntimeError("Research prediction service is unavailable")
        # The established service returns startup-cached results; inference is not repeated here.
        return ResearchPredictionResponse.model_validate(
            self.research_service.get_fixture_prediction(member_key)
        )

    @staticmethod
    def for_patient(patient_id: str) -> CKDRiskAnalysisOutput:
        return CKDRiskAnalysisOutput(
            patient_id=patient_id,
            status="unavailable_for_clinical_patient",
            reason=(
                "No live clinical inference contract exists. Synthetic B000-B011 "
                "scores remain isolated from patient-service records."
            ),
        )
