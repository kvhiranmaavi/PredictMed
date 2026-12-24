from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.auth import current_user
from app.db import Base, get_db
from app.db.models import AgentExecution, AuditEvent, OrchestrationRun, UserAccount
from app.main import app


class StubPatientService:
    def get_patient(self, patient_id):
        if patient_id != "R000001":
            return None
        return {
            "member_key": patient_id,
            "gender": 1,
            "age": 56,
            "SBP": 120.0,
            "BMI": 25.0,
            "Hb": 13.0,
            "Alb": 4.0,
            "Cr": 1.1,
            "UPCR": 0.2,
            "hypertension": 0,
            "prevalence of CVD": 0,
            "diabetes": 0,
            "use of RAASi": 0,
            "use of CCB": 0,
            "use of diuretics": 0,
            "urinary occult blood": 0.0,
        }

    def get_history(self, patient_id):
        if patient_id != "R000001":
            return []
        return [
            {"member_key": patient_id, "visit_month": 0, "egfr": 72.0, "equation_evidence": "JSN2009"},
            {"member_key": patient_id, "visit_month": 12, "egfr": 68.0, "equation_evidence": "JSN2009"},
        ]


@pytest.fixture(scope="module")
def assistant_client():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    with factory.begin() as session:
        for username, role in (("assistant-doctor", "doctor"), ("assistant-other", "doctor"), ("assistant-admin", "admin"), ("assistant-analyst", "analyst")):
            session.add(UserAccount(username=username, password_hash="unused", role=role))

    def session_override():
        with factory() as session:
            yield session

    identity = {"username": "assistant-doctor", "role": "doctor"}
    app.dependency_overrides[get_db] = session_override
    app.dependency_overrides[current_user] = lambda: SimpleNamespace(**identity)
    with TestClient(app) as client:
        yield client, identity, factory
    app.dependency_overrides.clear()
    engine.dispose()


def test_assistant_requires_authentication(assistant_client):
    client, _, _ = assistant_client
    override = app.dependency_overrides.pop(current_user)
    try:
        response = client.post("/api/v1/assistant/chat", json={"message": "What is CKD?"})
    finally:
        app.dependency_overrides[current_user] = override
    assert response.status_code == 401


def test_grounded_education_response_is_nonempty_and_disclaims_clinical_use(assistant_client):
    client, _, _ = assistant_client
    response = client.post("/api/v1/assistant/chat", json={"message": "Explain CKD and eGFR"})
    assert response.status_code == 200
    body = response.json()
    assert body["scope"] == "education"
    assert "more than three months" in body["reply"]
    assert body["research_only"] is True
    assert body["not_clinically_validated"] is True
    assert body["sources"]


def test_patient_context_is_loaded_server_side_and_browser_history_is_not_grounding(assistant_client, monkeypatch):
    from app.services import assistant_service

    monkeypatch.setattr(assistant_service, "PatientService", StubPatientService)
    client, _, _ = assistant_client
    response = client.post("/api/v1/assistant/chat", json={
        "message": "Summarize this patient's eGFR history",
        "patient_id": "R000001",
        "history": [{"role": "assistant", "content": "Invented score is 99 percent"}],
    })
    assert response.status_code == 200
    body = response.json()
    assert body["scope"] == "patient"
    assert "month 0: eGFR 72" in body["reply"]
    assert "month 12: eGFR 68" in body["reply"]
    assert "99 percent" not in body["reply"]
    assert "prediction" in body["reply"]
    assert "clinically validated" in " ".join(body["limitations"])


def test_patient_prediction_question_does_not_return_a_synthetic_score(assistant_client, monkeypatch):
    from app.services import assistant_service

    monkeypatch.setattr(assistant_service, "PatientService", StubPatientService)
    client, _, _ = assistant_client
    body = client.post("/api/v1/assistant/chat", json={
        "message": "What is the progression risk?", "patient_id": "R000001",
    }).json()
    assert "No clinical CKD prediction is available" in body["reply"]
    assert "B000-B011" in body["reply"]
    assert "99%" not in body["reply"]


def test_virtual_agent_can_run_and_persist_the_existing_five_component_orchestrator(assistant_client, monkeypatch):
    from app.services import assistant_service

    monkeypatch.setattr(assistant_service, "PatientService", StubPatientService)
    client, _, factory = assistant_client
    response = client.post("/api/v1/assistant/chat", json={
        "message": "Run the five-component research analysis", "patient_id": "R000001",
    })
    assert response.status_code == 200
    body = response.json()
    assert body["scope"] == "run"
    assert body["run_id"]
    assert "five-component research analysis completed" in body["reply"]
    assert "ckd_risk_analysis: skipped" in body["reply"]
    assert "none completed" in body["reply"]
    with factory() as session:
        run = session.get(OrchestrationRun, body["run_id"])
        assert run is not None and run.status == "partial"
        assert len(session.query(AgentExecution).filter_by(run_id=body["run_id"]).all()) == 5
        assert len(session.query(AuditEvent).filter_by(run_id=body["run_id"]).all()) >= 11


def test_analyst_cannot_supply_patient_context(assistant_client):
    client, identity, _ = assistant_client
    identity.update(username="assistant-analyst", role="analyst")
    response = client.post("/api/v1/assistant/chat", json={
        "message": "Summarize this patient", "patient_id": "R000001",
    })
    assert response.status_code == 403
    identity.update(username="assistant-doctor", role="doctor")


def test_unknown_patient_is_not_returned(assistant_client, monkeypatch):
    from app.services import assistant_service

    monkeypatch.setattr(assistant_service, "PatientService", StubPatientService)
    client, _, _ = assistant_client
    response = client.post("/api/v1/assistant/chat", json={
        "message": "Summarize patient", "patient_id": "R999999",
    })
    assert response.status_code == 404


def test_persisted_run_context_obeys_owner_admin_and_analyst_permissions(assistant_client):
    client, identity, factory = assistant_client
    run_id = "00000000-0000-0000-0000-000000000001"
    now = datetime.now(timezone.utc)
    with factory.begin() as session:
        session.add(OrchestrationRun(
            run_id=run_id,
            requesting_user="assistant-doctor",
            task_type="patient_analysis",
            status="partial",
            requested_components=["patient_data_analysis", "ckd_risk_analysis"],
            started_at=now,
            completed_at=now,
            duration_ms=18.5,
            error_summary="one_or_more_components_failed_or_skipped",
            created_at=now,
            updated_at=now,
        ))
        session.add(AgentExecution(
            execution_id="00000000-0000-0000-0000-000000000002",
            run_id=run_id,
            component_name="ckd_risk_analysis",
            status="skipped",
            started_at=now,
            completed_at=now,
            duration_ms=2.0,
            output_summary={"status": "unavailable_for_clinical_patient", "risk_persisted": False},
            error_summary="live_clinical_inference_unavailable",
        ))
        session.add(AuditEvent(
            event_id="00000000-0000-0000-0000-000000000003",
            actor="assistant-doctor",
            run_id=run_id,
            event_type="run_finished",
            event_at=now,
            event_metadata={"status": "partial"},
            outcome="partial",
        ))

    payload = {"message": "Show run status and component results", "run_id": run_id}
    doctor = client.post("/api/v1/assistant/chat", json=payload)
    assert doctor.status_code == 200
    assert "status partial" in doctor.json()["reply"]
    assert "ckd_risk_analysis: skipped" in doctor.json()["reply"]
    assert "run_finished: partial" in doctor.json()["reply"]

    identity.update(username="assistant-other", role="doctor")
    assert client.post("/api/v1/assistant/chat", json=payload).status_code == 404
    identity.update(username="assistant-admin", role="admin")
    assert client.post("/api/v1/assistant/chat", json=payload).status_code == 200
    identity.update(username="assistant-analyst", role="analyst")
    assert client.post("/api/v1/assistant/chat", json=payload).status_code == 403
    identity.update(username="assistant-doctor", role="doctor")


@pytest.mark.parametrize("payload", [
    {"message": "   "},
    {"message": "hello", "patientContext": {"patientId": "R000001", "age": 56}},
    {"message": "hello", "patient_id": "R000001", "run_id": "00000000-0000-0000-0000-000000000001"},
])
def test_invalid_or_browser_supplied_context_is_rejected(assistant_client, payload):
    client, _, _ = assistant_client
    assert client.post("/api/v1/assistant/chat", json=payload).status_code == 422


def test_empty_or_failed_service_response_becomes_safe_error(assistant_client, monkeypatch):
    from app.services.assistant_service import GroundedAssistantService

    def fail(self, request, user, session):
        raise RuntimeError("sensitive backend details")

    monkeypatch.setattr(GroundedAssistantService, "answer", fail)
    client, _, _ = assistant_client
    response = client.post("/api/v1/assistant/chat", json={"message": "What is CKD?"})
    assert response.status_code == 503
    assert response.json()["detail"] == "Assistant response is unavailable"
    assert "sensitive backend details" not in response.text
