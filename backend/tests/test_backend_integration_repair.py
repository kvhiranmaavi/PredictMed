"""Regression tests for the public snapshot; no private cohort needed."""
import csv
from pathlib import Path
from datetime import datetime, timezone, timedelta

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.core import auth
from app.db import get_db
from app.db.models import UserAccount
from app.main import app
from app.services import dataset_service
from scripts.import_clinical_csv import run_import


@pytest.fixture(scope="module")
def repaired_client(tmp_path_factory):
    d = tmp_path_factory.mktemp("integration")
    url = f"sqlite:///{d / 'migrated.db'}"
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("DATABASE_URL", url)
        command.upgrade(Config("alembic.ini"), "head")
        engine = create_engine(url)

        @event.listens_for(engine, "connect")
        def enable_foreign_keys(connection, _):
            connection.execute("PRAGMA foreign_keys=ON")

        factory = sessionmaker(engine, expire_on_commit=False, autoflush=False)
        with factory.begin() as db:
            for username, role in [("repair-admin", "admin"), ("repair-doctor", "doctor")]:
                db.add(UserAccount(username=username, password_hash=auth.hash_password("test-password-long"),
                                   role=role, is_active=True))
        def override():
            with factory() as db:
                yield db
        app.dependency_overrides[get_db] = override
        mp.setattr(auth, "JWT_SECRET", "test-only-integration-secret-at-least-32")
        mp.setattr(dataset_service, "DATASET_DIR", d / "missing")
        dataset_service.get_dataset_summary.cache_clear()
        with TestClient(app) as client:
            yield client, factory, d
        app.dependency_overrides.clear()
        dataset_service.get_dataset_summary.cache_clear()
        engine.dispose()


def login(client, name, password="test-password-long"):
    response = client.post("/api/v1/auth/login", json={"username": name, "password": password})
    assert response.status_code == 200, response.text
    return {"Authorization": "Bearer " + response.json()["access_token"]}


def test_missing_cohort_does_not_block_operations_and_model(repaired_client):
    client, factory, d = repaired_client
    assert client.get("/api/v1/workspace").status_code == 401
    from app.api import health
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(health, "engine", factory.kw["bind"])
        ready = client.get("/api/v1/ready")
        assert ready.status_code == 200, ready.text
        assert ready.json()["database"] == "ready"
        assert ready.json()["research_model"] == "ready"
        mp.setattr(health, "engine", None)
        assert client.get("/api/v1/ready").status_code == 503
    admin = login(client, "repair-admin")
    doctor = login(client, "repair-doctor")
    for headers in (admin, doctor):
        response = client.get("/api/v1/workspace", headers=headers)
        assert response.status_code == 200, response.text
        assert response.json()["research_cohort_status"] == "unavailable"
        assert response.json()["coverage"]["baseline_patients"] is None
        assert response.json()["members"] == []
    assert client.get("/api/v1/admin/dashboard", headers=admin).status_code == 200
    assert client.get("/api/v1/datasets/summary").status_code == 503
    assert client.get("/api/v1/patients", headers=doctor).status_code == 503
    assert client.post("/api/v1/assistant/chat", json={"message":"Explain CKD and eGFR"}, headers=doctor).status_code == 200

    # Actual replay, not a mocked probability.
    fixture = Path(__file__).resolve().parents[2] / "models/ml-verification-workspace/backend_check/expected/research_scores.csv"
    with fixture.open() as stream:
        expected = {r["member_key"]: float(r["risk_12m"]) for r in csv.DictReader(stream) if r["eligibility"] == "research_scored"}
    for key, risk in expected.items():
        result = client.post("/api/v1/predictions/research", headers=doctor, json={"member_key":key})
        assert result.status_code == 200, result.text
        assert result.json()["risk_12m"] == pytest.approx(risk, abs=1e-10)
        assert result.json()["research_only"] is True
    # The original workforce fixtures are intentionally absent from the public zip.
    # Confirm failure is explicit, then test the pipeline with isolated, labelled test fixtures.
    from app.services import agent_orchestrator
    import hashlib
    import json
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(agent_orchestrator, "DATASET_DIR", d / "missing")
        assert client.get("/api/v1/agents/research/replay", headers=doctor).status_code == 503
        fixture_dir = d / "agent-test-fixtures"
        replay_dir = fixture_dir / "simulation/replay"
        replay_dir.mkdir(parents=True)
        assignments = fixture.parent.parent / "input/patients.csv"
        (replay_dir / "patients.csv").write_bytes(assignments.read_bytes())
        # Explicit test-only shift capacity, NOT the missing archived capacity.
        (fixture_dir / "simulation/nurse_capacity.csv").write_text(
            "team_id,nurse_id,work_date,shift_minutes,already_booked_minutes,is_synthetic\n"
            "T1,N1,2026-01-01,40,0,1\nT1,N2,2026-01-01,40,0,1\nT1,N3,2026-01-01,40,0,1\n")
        paths = ("simulation/replay/patients.csv", "simulation/nurse_capacity.csv")
        (fixture_dir / "manifest.json").write_text(json.dumps({
            name: hashlib.sha256((fixture_dir / name).read_bytes()).hexdigest() for name in paths}))
        mp.setattr(agent_orchestrator, "DATASET_DIR", fixture_dir)
        replay = client.get("/api/v1/agents/research/replay", headers=doctor)
        assert replay.status_code == 200, replay.text
        queue = replay.json()["queue"]
        assert len(replay.json()["summaries"]) == 12
        assert len(queue["proposed"]) == 6 and len(queue["overflow"]) == 6


def test_organization_import_doctor_nurse_end_to_end(repaired_client):
    client, _, _ = repaired_client
    admin = login(client, "repair-admin")
    doctor = login(client, "repair-doctor")
    base = "/api/v1/admin"
    staff = client.post(base + "/staff", headers=admin, json={
        "username":"repair-nurse", "password":"test-password-long", "full_name":"Test nurse", "role":"nurse"})
    assert staff.status_code == 201, staff.text
    nurse = login(client, "repair-nurse")
    csv_bytes = b"member_id,age,sex,egfr,observed_at,unit\nORG-REPAIR,62,female,48,2025-01-01,mL/min/1.73m2\n"
    response = client.post(base+"/imports/upload", headers=admin, files={"file":("fixture.csv",csv_bytes)})
    assert response.status_code == 201, response.text
    job = response.json()["job_id"]
    for action in ("validate", "process"):
        response = client.post(base+f"/imports/{job}/{action}",headers=admin)
        assert response.status_code == 200, response.text
    item = client.get(base+"/members",headers=admin).json()["items"][0]
    member_id = item["member_id"]
    url = base+"/members/"+member_id
    assert client.get(url,headers=doctor).status_code == 403
    assert client.put(url+"/assessment",headers=admin,json={
        "status":"clinical_review_required", "reason":"Test administrative review", "next_action":"Review available records"}).status_code == 200
    assert client.get(base+"/members?status=clinical_review_required",headers=doctor).json()["items"][0]["member_id"] == member_id
    assert client.get(url,headers=doctor).status_code == 200
    assert client.get(url,headers=nurse).status_code == 403
    assert client.post(url+"/assignment",headers=admin,json={"nurse_username":"repair-nurse"}).status_code == 200
    assignments = client.get(base+"/assignments",headers=nurse).json()
    assert assignments[0]["member"]["member_id"] == member_id
    assert client.get(url,headers=nurse).status_code == 200
    response = client.post(url+"/follow-ups",headers=nurse,json={
        "due_at":(datetime.now(timezone.utc)+timedelta(days=1)).isoformat(),"note":"Test follow-up"})
    assert response.status_code == 201, response.text
    task=response.json()["follow_up_id"]
    assert client.post(base+f"/follow-ups/{task}/complete",headers=nurse).status_code==200
    assert client.post(base+f"/assignments/{assignments[0]['assignment_id']}/return",headers=nurse).status_code==200
    assert client.get(base+"/assignments",headers=nurse).json()==[]
    assert client.get(url,headers=nurse).status_code==403
    assert client.put(url+"/assessment",headers=doctor,json={"status":"successfully_assessed","reason":"Test review complete","next_action":"Recorded human review"}).status_code==200
    assert client.get(base+"/members?status=clinical_review_required",headers=doctor).json()["items"]==[]
    assert client.get(base+"/dashboard",headers=admin).json()["total_members"]==1
    assert client.get(base+"/audit",headers=admin).json()["total"]>0


def test_historical_database_import_is_visible_to_api_and_agents(repaired_client):
    client, factory, d = repaired_client
    doctor = login(client, "repair-doctor")
    dataset = d / "fixture-cohort" / "clinical"
    dataset.mkdir(parents=True)
    (dataset/"baseline.csv").write_text(
        "member_key,gender,age,SBP,BMI,Hb,Alb,Cr,UPCR,hypertension,prevalence of CVD,diabetes,use of RAASi,use of CCB,use of diuretics,urinary occult blood\n"
        "TEST-R001,1,55,120,25,13,4,1,0.2,0,0,0,0,0,0,0\n")
    (dataset/"history.csv").write_text("member_key,visit_month,egfr,equation_evidence\nTEST-R001,0,72,JSN2009\nTEST-R001,6,70,JSN2009\nTEST-R001,12,68,JSN2009\n")
    with factory() as db:
        assert run_import(db, dataset.parent)["inserted"] == 4
    listing = client.get("/api/v1/patients",headers=doctor)
    assert listing.status_code == 200, listing.text
    assert listing.json()[0]["member_key"] == "TEST-R001"
    assert client.get("/api/v1/patients/search?q=TEST",headers=doctor).json()[0]["member_key"]=="TEST-R001"
    workspace = client.get("/api/v1/workspace",headers=doctor).json()
    assert workspace["research_cohort_status"]=="available"
    assert workspace["coverage"]["baseline_patients"]==1
    assert workspace["coverage"]["history_observations"]==3
    assert workspace["members"][0]["risk_12m"] is None
    result = client.post("/api/v1/agents/patients/TEST-R001/analysis",headers=doctor,json={})
    assert result.status_code==200, result.text
    assert result.json()["status"]=="partial"
    assert result.json()["clinical_prediction_available"] is False
    assert client.post("/api/v1/assistant/chat",headers=doctor,json={"message":"Summarize this patient","patient_id":"TEST-R001"}).status_code==200
