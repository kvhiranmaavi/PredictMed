import csv
import json
from pathlib import Path
import subprocess
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.api.auth import current_user
from app.db import get_db
from app.main import app
from app.services.research_prediction import ResearchPredictionService

WORKSPACE = Path(__file__).resolve().parents[2] / "models" / "ml-verification-workspace"


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        app.dependency_overrides[current_user] = lambda: SimpleNamespace(role="doctor")
        yield test_client
    app.dependency_overrides.clear()


def expected_scores():
    path = WORKSPACE / "backend_check" / "expected" / "research_scores.csv"
    with path.open(encoding="utf-8", newline="") as stream:
        return {
            row["member_key"]: float(row["risk_12m"])
            for row in csv.DictReader(stream)
            if row["eligibility"] == "research_scored"
        }


def test_model_loads_and_scores_all_verified_fixtures(client):
    expected = expected_scores()
    assert len(expected) == 12
    for member_key, risk in expected.items():
        response = client.post(
            "/api/v1/predictions/research", json={"member_key": member_key}
        )
        assert response.status_code == 200
        body = response.json()
        assert body["risk_12m"] == pytest.approx(risk, abs=1e-10)
        assert body["survival_at_12m"] == pytest.approx(1 - risk, abs=1e-10)
        assert body["synthetic_fixture"] is True
        assert body["research_only"] is True
        assert body["not_clinically_validated"] is True


def test_prediction_requires_authentication():
    with TestClient(app) as test_client:
        app.dependency_overrides.pop(current_user, None)
        app.dependency_overrides[get_db] = lambda: None
        response = test_client.post(
            "/api/v1/predictions/research", json={"member_key": "B000"}
        )
    assert response.status_code == 401
    app.dependency_overrides.clear()


def test_prediction_requires_doctor_or_admin(client):
    app.dependency_overrides[current_user] = lambda: SimpleNamespace(role="analyst")
    response = client.post("/api/v1/predictions/research", json={"member_key": "B000"})
    assert response.status_code == 403


@pytest.mark.parametrize(
    "payload",
    [{}, {"member_key": "not-a-fixture"}, {"member_key": "B012"}, {"member_key": "B000", "age": 42}],
)
def test_invalid_or_incomplete_research_request_is_rejected(client, payload):
    response = client.post("/api/v1/predictions/research", json=payload)
    assert response.status_code == 422


def test_model_loading_failure_is_reported_without_deserialization(tmp_path):
    service = ResearchPredictionService(workspace=tmp_path)
    with pytest.raises(FileNotFoundError):
        service.initialize()
    assert service.ready is False


def worker_payload():
    return {
        "status": "ready",
        "predictions": [
            {
                "member_key": f"B{i:03d}",
                "eligibility": "research_scored",
                "as_of": "2026-01-01",
                "risk_12m": 0.25,
                "survival_at_12m": 0.75,
                "prediction_window": "progression during months (12,24] from enrollment",
                "computed_at": "2026-12-24T00:00:00+00:00",
                "synthetic_fixture": True,
                "research_only": True,
                "not_clinically_validated": True,
            }
            for i in range(12)
        ],
        "agent_inputs": {
            "members": [
                {
                    "member_key": f"B{i:03d}",
                    "eligibility": "research_scored",
                    "source_eligibility": "schedule_ready",
                    "as_of": "2026-01-01",
                    "event_flags": "",
                    "flags": "",
                    "sudden_drop_review": False,
                    "synthetic_only": True,
                }
                for i in range(12)
            ],
            "timeline": [
                {
                    "member_key": f"B{i:03d}",
                    "date": day,
                    "egfr": 50.0,
                    "g_category": "G3a",
                    "a_category": "A1",
                }
                for i in range(12)
                for day in ("2025-01-01", "2025-07-01", "2026-01-01")
            ],
        },
    }


def configured_mock_service(tmp_path, monkeypatch, run_result):
    service = ResearchPredictionService(workspace=tmp_path)
    service.interpreter.parent.mkdir(parents=True)
    service.interpreter.touch()
    monkeypatch.setattr("app.services.research_prediction.subprocess.run", run_result)
    return service


def test_missing_ml_interpreter_does_not_fall_back(tmp_path):
    service = ResearchPredictionService(workspace=tmp_path)
    with pytest.raises(FileNotFoundError, match="Isolated ML interpreter"):
        service.initialize()
    assert not service.ready


def test_worker_timeout_fails_closed(tmp_path, monkeypatch):
    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], kwargs["timeout"])

    service = configured_mock_service(tmp_path, monkeypatch, timeout)
    with pytest.raises(RuntimeError, match="timed out"):
        service.initialize()
    assert not service.ready


def test_nonzero_worker_exit_fails_closed(tmp_path, monkeypatch):
    service = configured_mock_service(
        tmp_path, monkeypatch,
        lambda *args, **kwargs: SimpleNamespace(returncode=1, stdout="", stderr="worker failed"),
    )
    with pytest.raises(RuntimeError, match="worker failed"):
        service.initialize()


def test_malformed_worker_json_fails_closed(tmp_path, monkeypatch):
    service = configured_mock_service(
        tmp_path, monkeypatch,
        lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout="not json", stderr=""),
    )
    with pytest.raises(RuntimeError, match="malformed JSON"):
        service.initialize()


@pytest.mark.parametrize("mutation", ["missing", "duplicate", "invalid_risk", "missing_flag"])
def test_invalid_worker_predictions_fails_closed(tmp_path, monkeypatch, mutation):
    payload = worker_payload()
    if mutation == "missing":
        payload["predictions"].pop()
    elif mutation == "duplicate":
        payload["predictions"][-1] = dict(payload["predictions"][0])
    elif mutation == "invalid_risk":
        payload["predictions"][0]["risk_12m"] = float("nan")
    else:
        payload["predictions"][0].pop("research_only")
    service = configured_mock_service(
        tmp_path, monkeypatch,
        lambda *args, **kwargs: SimpleNamespace(
            returncode=0, stdout=json.dumps(payload), stderr=""
        ),
    )
    with pytest.raises(RuntimeError):
        service.initialize()
    assert service.ready is False
    assert service._predictions == {}


def test_successful_worker_result_is_cached_and_command_is_fixed(tmp_path, monkeypatch):
    calls = []

    def run(command, **kwargs):
        calls.append((command, kwargs))
        return SimpleNamespace(returncode=0, stdout=json.dumps(worker_payload()), stderr="")

    service = configured_mock_service(tmp_path, monkeypatch, run)
    service.initialize()
    assert service.ready is True
    assert service.get_fixture_prediction("B000")["risk_12m"] == 0.25
    assert set(service._predictions) == {f"B{i:03d}" for i in range(12)}
    command, options = calls[0]
    assert command == [str(service.interpreter), str(service.worker), "--workspace", str(tmp_path.resolve())]
    assert options["shell"] is False
    assert options["timeout"] > 0


def test_unsupported_fixture_lookup_is_rejected(tmp_path, monkeypatch):
    service = configured_mock_service(
        tmp_path, monkeypatch,
        lambda *args, **kwargs: SimpleNamespace(
            returncode=0, stdout=json.dumps(worker_payload()), stderr=""
        ),
    )
    service.initialize()
    with pytest.raises(KeyError):
        service.get_fixture_prediction("patient-123")


def test_research_agent_orchestrator_coordinates_synthetic_agents(client):
    response = client.get("/api/v1/agents/research/replay")
    assert response.status_code == 200
    body = response.json()
    assert body["agents"] == ["clinical_reasoning", "care_prioritization"]
    assert body["research_only"] is True
    assert body["synthetic_only"] is True
    assert body["not_clinically_validated"] is True
    assert body["automatic_actions_taken"] is False
    assert len(body["summaries"]) == 12
    assert len(body["queue"]["proposed"]) == 7
    assert len(body["queue"]["overflow"]) == 5
    assert body["queue"]["data_review"] == []
    assert all(item["requires_nurse_approval"] for item in body["queue"]["proposed"])


def test_research_agent_orchestrator_requires_doctor_or_admin(client):
    app.dependency_overrides[current_user] = lambda: SimpleNamespace(role="analyst")
    response = client.get("/api/v1/agents/research/replay")
    assert response.status_code == 403
