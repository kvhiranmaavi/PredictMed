"""Parent-process client for the isolated synthetic research inference worker."""

import json
import logging
import math
import os
import subprocess
from datetime import date, datetime
from pathlib import Path

logger = logging.getLogger("predictmed.research_model")
EXPECTED_IDS = {f"B{i:03d}" for i in range(12)}
REQUIRED_FLAGS = ("synthetic_fixture", "research_only", "not_clinically_validated")
WORKER_TIMEOUT_SECONDS = 180


class ResearchPredictionService:
    def __init__(self, workspace: Path | None = None) -> None:
        self.project_root = Path(__file__).resolve().parents[3]
        self.workspace = Path(workspace).resolve() if workspace is not None else (
            self.project_root / "models" / "ml-verification-workspace"
        ).resolve()
        self.interpreter = self.workspace / ".venv-ml" / (
            "Scripts/python.exe" if os.name == "nt" else "bin/python"
        )
        self.worker = Path(__file__).resolve().with_name("research_prediction_worker.py")
        self.ready = False
        self._predictions: dict[str, dict] = {}
        self._agent_inputs: dict[str, list[dict]] = {"members": [], "timeline": []}

    def _validate_result(self, payload: object) -> tuple[dict[str, dict], dict[str, list[dict]]]:
        if not isinstance(payload, dict) or payload.get("status") != "ready":
            raise RuntimeError("Research worker returned an invalid status")
        rows = payload.get("predictions")
        if not isinstance(rows, list) or len(rows) != 12:
            raise RuntimeError("Research worker did not return twelve predictions")
        result: dict[str, dict] = {}
        required = {
            "member_key", "eligibility", "as_of", "risk_12m", "survival_at_12m",
            "prediction_window", "computed_at", *REQUIRED_FLAGS,
        }
        for row in rows:
            if not isinstance(row, dict) or not required.issubset(row):
                raise RuntimeError("Research worker returned an incomplete prediction")
            key = row["member_key"]
            if not isinstance(key, str) or key not in EXPECTED_IDS or key in result:
                raise RuntimeError("Research worker returned invalid fixture IDs")
            if row["eligibility"] != "research_scored":
                raise RuntimeError("Research worker returned invalid eligibility")
            if any(row[flag] is not True for flag in REQUIRED_FLAGS):
                raise RuntimeError("Research worker omitted required research flags")
            risk = row["risk_12m"]
            survival = row["survival_at_12m"]
            if (
                isinstance(risk, bool) or not isinstance(risk, (int, float))
                or not math.isfinite(risk) or not 0 <= risk <= 1
                or isinstance(survival, bool) or not isinstance(survival, (int, float))
                or not math.isfinite(survival) or not 0 <= survival <= 1
                or not math.isclose(float(survival), 1.0 - float(risk), abs_tol=1e-12)
            ):
                raise RuntimeError("Research worker returned invalid risk values")
            try:
                date.fromisoformat(row["as_of"])
                datetime.fromisoformat(row["computed_at"].replace("Z", "+00:00"))
            except (AttributeError, TypeError, ValueError) as exc:
                raise RuntimeError("Research worker returned invalid timestamps") from exc
            if not isinstance(row["prediction_window"], str) or not row["prediction_window"]:
                raise RuntimeError("Research worker returned an invalid prediction window")
            result[key] = row
        if set(result) != EXPECTED_IDS:
            raise RuntimeError("Research worker response is missing fixtures")
        agent_inputs = payload.get("agent_inputs")
        if not isinstance(agent_inputs, dict):
            raise RuntimeError("Research worker omitted agent inputs")
        members = agent_inputs.get("members")
        timeline = agent_inputs.get("timeline")
        if not isinstance(members, list) or len(members) != 12:
            raise RuntimeError("Research worker returned incomplete agent members")
        member_map: dict[str, dict] = {}
        for member in members:
            if not isinstance(member, dict):
                raise RuntimeError("Research worker returned invalid agent member")
            key = member.get("member_key")
            if (
                not isinstance(key, str) or key not in EXPECTED_IDS or key in member_map
                or member.get("synthetic_only") is not True
                or member.get("eligibility") != result[key]["eligibility"]
                or member.get("source_eligibility") != "schedule_ready"
                or member.get("as_of") != result[key]["as_of"]
                or not isinstance(member.get("event_flags"), str)
                or not isinstance(member.get("flags"), str)
                or not isinstance(member.get("sudden_drop_review"), bool)
            ):
                raise RuntimeError("Research worker returned inconsistent agent member")
            member_map[key] = member
        if set(member_map) != EXPECTED_IDS or not isinstance(timeline, list) or not timeline:
            raise RuntimeError("Research worker returned incomplete agent history")
        seen_timeline: set[tuple[str, str]] = set()
        for observation in timeline:
            if not isinstance(observation, dict):
                raise RuntimeError("Research worker returned invalid agent history")
            key, when, egfr = (
                observation.get("member_key"), observation.get("date"), observation.get("egfr")
            )
            if not isinstance(key, str) or key not in EXPECTED_IDS or not isinstance(when, str):
                raise RuntimeError("Research worker returned invalid agent history key")
            try:
                date.fromisoformat(when)
            except ValueError as exc:
                raise RuntimeError("Research worker returned invalid agent history date") from exc
            if when > result[key]["as_of"] or (key, when) in seen_timeline:
                raise RuntimeError("Research worker returned future or duplicate history")
            if egfr is not None and (
                isinstance(egfr, bool) or not isinstance(egfr, (int, float))
                or not math.isfinite(egfr) or egfr <= 0
            ):
                raise RuntimeError("Research worker returned invalid agent eGFR")
            seen_timeline.add((key, when))
        if {key for key, _ in seen_timeline} != EXPECTED_IDS:
            raise RuntimeError("Research worker history is missing fixtures")
        return result, {"members": list(member_map.values()), "timeline": timeline}

    def initialize(self) -> None:
        """Invoke the fixed worker and cache results only after full validation."""
        self.ready = False
        self._predictions.clear()
        self._agent_inputs = {"members": [], "timeline": []}
        if not self.interpreter.is_file():
            raise FileNotFoundError("Isolated ML interpreter is unavailable")
        if not self.worker.is_file():
            raise FileNotFoundError("Research worker entry point is unavailable")
        command = [
            str(self.interpreter), str(self.worker), "--workspace", str(self.workspace),
        ]
        try:
            completed = subprocess.run(
                command,
                shell=False,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=WORKER_TIMEOUT_SECONDS,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            logger.error("Research worker timed out after %s seconds", WORKER_TIMEOUT_SECONDS)
            raise RuntimeError("Research worker timed out") from exc
        except (OSError, UnicodeError) as exc:
            logger.error("Research worker could not be started: %s", type(exc).__name__)
            raise RuntimeError("Research worker could not be started") from exc
        if completed.returncode != 0:
            logger.error(
                "Research worker failed (exit %s); stderr: %s",
                completed.returncode, completed.stderr[-4000:],
            )
            raise RuntimeError("Research worker failed")
        try:
            payload = json.loads(completed.stdout)
        except (json.JSONDecodeError, TypeError) as exc:
            logger.error("Research worker returned malformed JSON; stderr: %s", completed.stderr[-4000:])
            raise RuntimeError("Research worker returned malformed JSON") from exc
        predictions, agent_inputs = self._validate_result(payload)
        self._predictions = predictions
        self._agent_inputs = agent_inputs
        self.ready = True
        logger.info("Isolated research worker initialized; cached %d synthetic fixtures", len(predictions))

    def get_fixture_prediction(self, member_key: str) -> dict:
        if not self.ready:
            raise RuntimeError("Research model is unavailable")
        try:
            return dict(self._predictions[member_key])
        except KeyError as exc:
            raise KeyError(member_key) from exc

    def get_agent_replay_inputs(self) -> dict[str, list[dict]]:
        if not self.ready or len(self._agent_inputs["members"]) != 12:
            raise RuntimeError("Research agent inputs are unavailable")
        return {
            "members": [dict(member) for member in self._agent_inputs["members"]],
            "timeline": [dict(row) for row in self._agent_inputs["timeline"]],
        }
