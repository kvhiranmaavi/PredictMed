"""Coordinates only the verified B000-B011 synthetic research workflow."""

import csv
import hashlib
import json
from pathlib import Path

from app.agents.ckd_risk_analysis import CKDRiskAnalysisAgent
from app.agents.care_prioritization import prioritize
from app.agents.clinical_reasoning import clinical_reasoning
from app.core.config import DATASET_DIR
from app.services.research_prediction import ResearchPredictionService

EXPECTED_IDS = {f"B{i:03d}" for i in range(12)}


class AgentOrchestratorError(RuntimeError):
    """Safe failure while preparing the synthetic research agent replay."""


class ResearchAgentOrchestrator:
    def __init__(self, prediction_service: ResearchPredictionService) -> None:
        self.prediction_service = prediction_service
        self.risk_agent = CKDRiskAnalysisAgent(prediction_service)

    @staticmethod
    def _read_csv(path: Path) -> list[dict[str, str]]:
        with path.open("r", encoding="utf-8-sig", newline="") as stream:
            return list(csv.DictReader(stream))

    @staticmethod
    def _verify_dataset_file(relative: str) -> Path:
        manifest_path = DATASET_DIR / "manifest.json"
        if not manifest_path.is_file():
            raise AgentOrchestratorError("Verified research assignment/capacity dataset is missing")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        expected = manifest.get(relative)
        path = DATASET_DIR / Path(relative)
        if not isinstance(expected, str) or not path.is_file():
            raise AgentOrchestratorError("Synthetic agent fixture is unavailable")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != expected.lower():
            raise AgentOrchestratorError("Synthetic agent fixture verification failed")
        return path

    def run_research_replay(self, review_minutes: int = 20) -> dict:
        if not self.prediction_service.ready:
            raise AgentOrchestratorError("Research prediction service is unavailable")
        try:
            inputs = self.prediction_service.get_agent_replay_inputs()
            predictions = {
                member_key: self.risk_agent.score_research_fixture(member_key).model_dump(mode="json")
                for member_key in EXPECTED_IDS
            }
            members = {row["member_key"]: row for row in inputs["members"]}
            grouped_history: dict[str, list[dict]] = {key: [] for key in EXPECTED_IDS}
            for observation in inputs["timeline"]:
                grouped_history[observation["member_key"]].append(observation)
            if set(members) != EXPECTED_IDS or set(predictions) != EXPECTED_IDS:
                raise AgentOrchestratorError("Research replay fixture set is incomplete")
            dates = {predictions[key]["as_of"] for key in EXPECTED_IDS}
            if len(dates) != 1:
                raise AgentOrchestratorError("Research replay snapshots do not match")
            work_date = dates.pop()

            summaries = []
            for key in sorted(EXPECTED_IDS):
                prediction = predictions[key]
                context = members[key]
                if context["as_of"] != prediction["as_of"] or context["synthetic_only"] is not True:
                    raise AgentOrchestratorError("Research agent input provenance does not match")
                score = {
                    "member_key": key,
                    "as_of": prediction["as_of"],
                    "synthetic_only": True,
                    "eligibility": prediction["eligibility"],
                    "risk_12m": prediction["risk_12m"],
                    "sudden_drop_review": context["sudden_drop_review"],
                    "flags": context["flags"],
                    "event_flags": context["event_flags"],
                }
                summaries.append(clinical_reasoning(score, grouped_history[key]))

            assignment_path = self._verify_dataset_file("simulation/replay/patients.csv")
            capacity_path = self._verify_dataset_file("simulation/nurse_capacity.csv")
            assignments = self._read_csv(assignment_path)
            capacity = self._read_csv(capacity_path)
            if (
                len(assignments) != 12
                or {row.get("member_key") for row in assignments} != EXPECTED_IDS
                or any(row.get("is_synthetic") != "1" for row in assignments)
                or any(row.get("prediction_date") != work_date for row in assignments)
            ):
                raise AgentOrchestratorError("Synthetic assignment fixture is incompatible")
            day_capacity = [row for row in capacity if row.get("work_date") == work_date]
            if not day_capacity or any(row.get("is_synthetic") != "1" for row in day_capacity):
                raise AgentOrchestratorError("Synthetic capacity fixture is incompatible")
            queue = prioritize(summaries, assignments, day_capacity, work_date, review_minutes)
            return {
                "research_only": True,
                "synthetic_only": True,
                "not_clinically_validated": True,
                "automatic_actions_taken": False,
                "work_date": work_date,
                "agents": ["clinical_reasoning", "care_prioritization"],
                "summaries": summaries,
                "queue": queue,
                "limitations": [
                    "Deterministic research agents; no LLM or autonomous planner is used.",
                    "Queue entries are drafts and require nurse approval.",
                    "No notifications, persistence, assignment changes, or clinical actions occur.",
                    "Only synthetic B000-B011 fixtures are supported.",
                ],
            }
        except AgentOrchestratorError:
            raise
        except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
            raise AgentOrchestratorError("Research agent replay is unavailable") from exc
