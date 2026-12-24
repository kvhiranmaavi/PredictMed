import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core import auth
from app.db import Base, get_db
from app.db.models import UserAccount
from app.main import app


@pytest.fixture
def client(monkeypatch, tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'workspace.db'}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)

    def override_db():
        with factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    monkeypatch.setattr(auth, "JWT_SECRET", "workspace-tests-secret-32-bytes")
    with factory.begin() as session:
        session.add_all(
            [
                UserAccount(username="workspace-doctor", password_hash="x", role="doctor"),
                UserAccount(username="workspace-admin", password_hash="x", role="admin"),
                UserAccount(username="workspace-analyst", password_hash="x", role="analyst"),
                UserAccount(username="workspace-nurse", password_hash="x", role="nurse"),
            ]
        )
    tokens = {
        role: auth.create_access_token(username, role)
        for role, username in [
            ("doctor", "workspace-doctor"),
            ("admin", "workspace-admin"),
            ("analyst", "workspace-analyst"),
            ("nurse", "workspace-nurse"),
        ]
    }
    with TestClient(app) as test_client:
        yield test_client, tokens
    app.dependency_overrides.clear()
    engine.dispose()


def test_doctor_workspace_maps_real_baseline_and_undated_history(client):
    test_client, tokens = client
    response = test_client.get(
        "/api/v1/workspace", headers={"Authorization": "Bearer " + tokens["doctor"]}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["individual_records_available"] is True
    assert body["coverage"] == {
        "baseline_patients": 747,
        "history_observations": 2241,
        "clinical_predictions_available": 0,
    }
    assert len(body["members"]) == 747
    member = body["members"][0]
    assert member["member_key"]
    assert member["risk_12m"] is None
    assert member["prediction_status"] == "No eligible clinical prediction available."
    assert [item["visit_month"] for item in member["history"]] == [0, 6, 12]
    assert all("date" not in item for item in member["history"])
    assert member["history"][0]["equation_evidence"]


def test_workspace_requires_authentication_and_admin_gets_supported_view(client):
    test_client, tokens = client
    assert test_client.get("/api/v1/workspace").status_code == 401
    response = test_client.get(
        "/api/v1/workspace", headers={"Authorization": "Bearer " + tokens["admin"]}
    )
    assert response.status_code == 200
    assert response.json()["individual_records_available"] is True
    assert len(response.json()["members"]) == 747


def test_analyst_workspace_contains_aggregate_only_and_cannot_read_patient(client):
    test_client, tokens = client
    headers = {"Authorization": "Bearer " + tokens["analyst"]}
    response = test_client.get("/api/v1/workspace", headers=headers)
    assert response.status_code == 200
    assert response.json()["individual_records_available"] is False
    assert response.json()["members"] == []
    assert response.json()["coverage"]["baseline_patients"] == 747
    assert test_client.get("/api/v1/patients/unknown", headers=headers).status_code == 403
    assert test_client.get("/api/v1/patients/unknown/history", headers=headers).status_code == 403
    assert test_client.get("/api/v1/patients", headers=headers).status_code == 403
    assert test_client.get("/api/v1/patients/search?q=B", headers=headers).status_code == 403


def test_nurse_workspace_is_aggregate_only_until_assignments_exist(client):
    test_client, tokens = client
    headers = {"Authorization": "Bearer " + tokens["nurse"]}
    response = test_client.get("/api/v1/workspace", headers=headers)
    assert response.status_code == 200
    assert response.json()["user"]["role"] == "nurse"
    assert response.json()["individual_records_available"] is False
    assert response.json()["members"] == []
    assert response.json()["coverage"]["baseline_patients"] == 747
    assert test_client.get("/api/v1/patients", headers=headers).status_code == 403
    assert test_client.get("/api/v1/agents/runs", headers=headers).status_code == 403


def test_unsupported_workflow_actions_are_not_implemented(client):
    test_client, tokens = client
    response = test_client.post(
        "/api/v1/workspace/actions",
        headers={"Authorization": "Bearer " + tokens["admin"]},
        json={"type": "Approve"},
    )
    assert response.status_code == 404

