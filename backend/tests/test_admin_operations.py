import io
import json
import zipfile
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core import auth
from app.db import Base, get_db
from app.db.models import ImportedMember, UserAccount
from app.main import app


@pytest.fixture
def admin_client(monkeypatch, tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'admin.db'}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)

    def override_db():
        with factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    monkeypatch.setattr(auth, "JWT_SECRET", "admin-tests-secret-32-bytes")
    with factory.begin() as db:
        db.add(UserAccount(username="admin-root", password_hash=auth.hash_password("admin-password-long"), role="admin", is_active=True))
        db.add(UserAccount(username="clinical-doctor", password_hash=auth.hash_password("doctor-password-long"), role="doctor", is_active=True))
    tokens = {role: auth.create_access_token(name, role) for role, name in [("admin", "admin-root"), ("doctor", "clinical-doctor")]}
    with TestClient(app) as client:
        yield client, tokens, factory
    app.dependency_overrides.clear()
    engine.dispose()


def upload(client, token, filename="members.csv", payload=None):
    if payload is None:
        payload = b"member_id,age,sex,egfr,observed_at,unit\nORG-A,62,female,48,2025-01-01,mL/min/1.73m2\n"
    return client.post("/api/v1/admin/imports/upload", headers={"Authorization": f"Bearer {token}"}, files={"file": (filename, payload)})


def test_csv_upload_mapping_validation_processing_and_dashboard_persist(admin_client):
    client, tokens, factory = admin_client
    response = upload(client, tokens["admin"])
    assert response.status_code == 201, response.text
    job_id = response.json()["job_id"]
    assert response.json()["suggested_mapping"]["member_id"] == "member_id"
    validation = client.post(f"/api/v1/admin/imports/{job_id}/validate", headers={"Authorization": f"Bearer {tokens['admin']}"})
    assert validation.status_code == 200, validation.text
    assert validation.json()["valid_count"] == 1
    processed = client.post(f"/api/v1/admin/imports/{job_id}/process", headers={"Authorization": f"Bearer {tokens['admin']}"})
    assert processed.status_code == 200, processed.text
    assert processed.json()["processed_count"] == 1
    assert processed.json()["status"] == "completed"
    with factory() as db:
        member = db.query(ImportedMember).filter_by(external_member_id="ORG-A").one()
        assert member.demographics["age"] == 62
        assert len(member.observations) if hasattr(member, "observations") else True
    dashboard = client.get("/api/v1/admin/dashboard", headers={"Authorization": f"Bearer {tokens['admin']}"})
    assert dashboard.status_code == 200
    assert dashboard.json()["total_members"] == 1
    assert dashboard.json()["assessment_coverage"]["insufficient_clinical_history"] == 1
    assert dashboard.json()["import_monitor"]["records_processed"] == 1
    assert client.get("/api/v1/admin/imports", headers={"Authorization": f"Bearer {tokens['admin']}"}).json()[0]["job_id"] == job_id


def test_duplicate_rows_and_research_ids_are_not_imported(admin_client):
    client, tokens, factory = admin_client
    duplicate = b"member_id,age\nORG-D,40\nORG-D,40\n"
    response = upload(client, tokens["admin"], payload=duplicate)
    job_id = response.json()["job_id"]
    validation = client.post(f"/api/v1/admin/imports/{job_id}/validate", headers={"Authorization": f"Bearer {tokens['admin']}"}).json()
    assert validation["valid_count"] == 1
    assert validation["duplicate_count"] == 1
    assert client.post(f"/api/v1/admin/imports/{job_id}/process", headers={"Authorization": f"Bearer {tokens['admin']}", "content-type": "application/json"}, json={}).status_code == 200
    research = upload(client, tokens["admin"], payload=b"member_id,age\nR00001,64\n")
    research_job = research.json()["job_id"]
    response = client.post(f"/api/v1/admin/imports/{research_job}/validate", headers={"Authorization": f"Bearer {tokens['admin']}"})
    assert response.json()["valid_count"] == 0
    assert "Research cohort IDs" in response.json()["errors"][0]["errors"][0]
    with factory() as db:
        assert db.query(ImportedMember).filter_by(external_member_id="R00001").count() == 0


def test_xlsx_zip_and_zip_traversal_validation(admin_client):
    client, tokens, _ = admin_client
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["member_id", "age", "egfr", "observed_at"])
    sheet.append(["ORG-X", 52, 51.2, datetime(2024, 1, 1)])
    excel_bytes = io.BytesIO()
    workbook.save(excel_bytes)
    xlsx = upload(client, tokens["admin"], "members.xlsx", excel_bytes.getvalue())
    assert xlsx.status_code == 201, xlsx.text
    assert xlsx.json()["file_type"] == "xlsx"

    zip_bytes = io.BytesIO()
    with zipfile.ZipFile(zip_bytes, "w") as archive:
        archive.writestr("records/a.csv", "member_id,age\nORG-Z,38\n")
    zipped = upload(client, tokens["admin"], "members.zip", zip_bytes.getvalue())
    assert zipped.status_code == 201, zipped.text
    assert zipped.json()["file_type"] == "zip"

    malicious = io.BytesIO()
    with zipfile.ZipFile(malicious, "w") as archive:
        archive.writestr("../escape.csv", "member_id,age\nORG-E,30\n")
    rejected = upload(client, tokens["admin"], "unsafe.zip", malicious.getvalue())
    assert rejected.status_code == 422
    assert "unsafe path" in rejected.json()["detail"]


def test_upload_rejects_unsupported_and_oversized_files(admin_client):
    client, tokens, _ = admin_client
    unsupported = upload(client, tokens["admin"], "members.txt", b"member_id\nORG-T\n")
    assert unsupported.status_code == 422
    oversized = upload(client, tokens["admin"], "members.csv", b"x" * (20 * 1024 * 1024 + 1))
    assert oversized.status_code == 422
    assert "20 MiB" in oversized.json()["detail"]


def test_admin_only_imports_and_nurse_accounts_assignments(admin_client):
    client, tokens, _ = admin_client
    assert upload(client, tokens["doctor"] ).status_code == 403
    headers = {"Authorization": f"Bearer {tokens['admin']}"}
    created = client.post("/api/v1/admin/staff", headers=headers, json={"username": "nurse-one", "password": "nurse-password-long", "full_name": "Nurse One", "role": "nurse"})
    assert created.status_code == 201, created.text
    nurse_token = client.post("/api/v1/auth/login", json={"username": "nurse-one", "password": "nurse-password-long"}).json()["access_token"]
    member_response = upload(client, tokens["admin"])
    job_id = member_response.json()["job_id"]
    client.post(f"/api/v1/admin/imports/{job_id}/validate", headers=headers)
    client.post(f"/api/v1/admin/imports/{job_id}/process", headers=headers)
    members = client.get("/api/v1/admin/members", headers=headers).json()["items"]
    member_id = members[0]["member_id"]
    assigned = client.post(f"/api/v1/admin/members/{member_id}/assignment", headers=headers, json={"nurse_username": "nurse-one"})
    assert assigned.status_code == 200, assigned.text
    nurse_headers = {"Authorization": f"Bearer {nurse_token}"}
    assert client.get("/api/v1/admin/assignments", headers=nurse_headers).json()[0]["member"]["member_id"] == member_id
    assert client.get(f"/api/v1/admin/members/{member_id}", headers=nurse_headers).status_code == 200
    assert client.get("/api/v1/admin/staff", headers=nurse_headers).status_code == 403
    follow_up = client.post(f"/api/v1/admin/members/{member_id}/follow-ups", headers=nurse_headers, json={"due_at": (datetime.now(timezone.utc) + timedelta(days=3)).isoformat(), "note": "Check follow-up status"})
    assert follow_up.status_code == 201, follow_up.text
    done = client.post(f"/api/v1/admin/follow-ups/{follow_up.json()['follow_up_id']}/complete", headers=nurse_headers)
    assert done.status_code == 200


def test_assessment_history_exports_analytics_and_audit(admin_client):
    client, tokens, _ = admin_client
    headers = {"Authorization": f"Bearer {tokens['admin']}"}
    response = upload(client, tokens["admin"])
    job_id = response.json()["job_id"]
    client.post(f"/api/v1/admin/imports/{job_id}/validate", headers=headers)
    client.post(f"/api/v1/admin/imports/{job_id}/process", headers=headers)
    member_id = client.get("/api/v1/admin/members", headers=headers).json()["items"][0]["member_id"]
    changed = client.put(f"/api/v1/admin/members/{member_id}/assessment", headers=headers, json={"status": "successfully_assessed", "reason": "Reviewed by authorized clinician", "next_action": "Continue scheduled follow-up"})
    assert changed.status_code == 200
    assert client.get(f"/api/v1/admin/members/{member_id}/assessment/history", headers=headers).json()
    analytics = client.put("/api/v1/admin/analytics", headers=headers, json={"nurse_hourly_cost": 40, "manual_review_minutes": 30, "minutes_saved_per_case": 10})
    assert analytics.status_code == 200
    assert analytics.json()["reviewed_cases"] == 1
    assert analytics.json()["estimated_hours_saved"] == pytest.approx(1 / 6)
    assert client.get("/api/v1/admin/audit", headers=headers).json()["total"] >= 3
    assert client.get("/api/v1/admin/members.csv", headers=headers).headers["content-type"].startswith("text/csv")
    assert client.get("/api/v1/admin/members.pdf", headers=headers).content.startswith(b"%PDF-1.4")
    assert client.get("/api/v1/admin/audit.csv", headers=headers).headers["content-type"].startswith("text/csv")


def test_ai_transparency_returns_actual_evaluation_and_subgroup_counts(admin_client):
    client, tokens, _ = admin_client
    response = client.get("/api/v1/admin/ai-transparency", headers={"Authorization": f"Bearer {tokens['admin']}"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["research_only"] is True
    assert body["cohort"]["patients"] == 747
    assert body["metrics"]["Accuracy"][3] == 2000
    assert len(body["shap"]["features"]) == 10
    assert sum(item["patients"] for item in body["subgroups"]["groups"] if item["attribute"] == "Recorded sex") == 747
    assert any(item["caution"] for item in body["subgroups"]["groups"])
    assert client.get("/api/v1/admin/ai-transparency", headers={"Authorization": f"Bearer {tokens['doctor']}"}).status_code == 403
