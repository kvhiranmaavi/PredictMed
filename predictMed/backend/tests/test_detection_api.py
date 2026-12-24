"""Actual API -> migrated SQLAlchemy database -> LangGraph -> persisted response."""
import copy
import csv
import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, inspect, select
from sqlalchemy.orm import Session, sessionmaker

from app.core import auth
from app.db import get_db
from app.db.models import DetectionAssessmentRun, UserAccount
from app.main import app
from app.services.canonical_store import import_stage_c, read_stage_c
from agents.detection.integration import DetectionService, synthetic_patient_bundle

BACKEND = Path(__file__).resolve().parents[1]
BEFORE = "2026-12-22T23:59:00+05:30"
AFTER = "2026-12-23T23:59:00+05:30"
BASE = "/api/v1/patients/"
P1, P2 = "SYN-C-0001", "SYN-C-0002"


@pytest.fixture(scope="module")
def dataset():
    path = os.environ.get("PREDICTMED_STAGE_C_DATASET")
    if not path:
        pytest.skip("Set PREDICTMED_STAGE_C_DATASET to the pinned Stage C fixture")
    return Path(path)


@pytest.fixture()
def research(tmp_path, monkeypatch, dataset):
    url = f"sqlite:///{tmp_path / 'api.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    config = Config(str(BACKEND / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND / "migrations"))
    command.upgrade(config, "0003_detection_canonical_store")
    engine = create_engine(url)
    with Session(engine) as session:
        import_stage_c(session, dataset)
    with Session(engine) as session, session.begin():
        for username, role in (("reviewer", "doctor"), ("other-doctor", "doctor"),
                               ("analyst", "analyst"), ("admin-user", "admin")):
            session.add(UserAccount(username=username, role=role,
                                    password_hash=auth.hash_password("test-only-password")))
    command.upgrade(config, "head")
    factory = sessionmaker(engine, expire_on_commit=False)

    def override_db():
        with factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    monkeypatch.setattr(auth, "JWT_SECRET", "test-only-research-secret")
    monkeypatch.setenv("PREDICTMED_ENABLE_RESEARCH_DETECTION", "1")
    monkeypatch.setenv("PREDICTMED_RESEARCH_REVIEWERS", "reviewer,admin-user,analyst")
    with TestClient(app) as client:
        tokens = {}
        for username in ("reviewer", "other-doctor", "analyst", "admin-user"):
            login = client.post("/api/v1/auth/login", json={
                "username": username, "password": "test-only-password"})
            assert login.status_code == 200
            tokens[username] = {"Authorization": "Bearer " + login.json()["access_token"]}
        yield client, factory, tokens, engine, config
    app.dependency_overrides.clear()
    engine.dispose()


def assess(client, tokens, member=P1, request_id="id1", as_of=BEFORE, **kwargs):
    return client.post(BASE + member + "/assess", headers=tokens["reviewer"],
                       json={"request_id": request_id, "as_of_at": as_of, **kwargs})


def count(factory):
    with factory() as session:
        return session.scalar(select(func.count()).select_from(DetectionAssessmentRun))


def test_opt_in_role_and_allowlist(research, monkeypatch):
    client, factory, tokens, _, _ = research
    path = "/api/v1/detection/patients"
    assert client.get(path).status_code == 401
    assert client.get(path, headers=tokens["analyst"]).status_code == 403
    assert client.get(path, headers=tokens["other-doctor"]).status_code == 403
    assert client.get(path, headers=tokens["admin-user"]).status_code == 200
    members = client.get(path, headers=tokens["reviewer"]).json()["member_keys"]
    assert len(members) == 100 and members[0] == P1 and members[-1] == "SYN-C-0100"
    assert client.get(path + "?offset=99&limit=2", headers=tokens["reviewer"]).json()["member_keys"] == ["SYN-C-0100"]
    monkeypatch.delenv("PREDICTMED_ENABLE_RESEARCH_DETECTION")
    assert assess(client, tokens).status_code == 503
    assert count(factory) == 0


def test_create_retry_conflict_and_independent_actor(research):
    client, factory, tokens, _, _ = research
    first = assess(client, tokens)
    assert first.status_code == 201, first.text
    record = first.json()
    assert record["requested_by"] == "reviewer"
    assert record["response"]["research_only"] is True
    assert record["response"]["prediction_dispatch_allowed"] is False
    repeat = assess(client, tokens)
    assert repeat.status_code == 200 and repeat.json() == record
    assert assess(client, tokens, as_of=AFTER).status_code == 409
    assert assess(client, tokens, member=P2).status_code == 409
    assert count(factory) == 1
    admin = client.post(BASE + P1 + "/assess", headers=tokens["admin-user"],
                         json={"request_id": "id1", "as_of_at": BEFORE})
    assert admin.status_code == 201 and count(factory) == 2


def test_read_history_alerts_and_patient_scope(research):
    client, factory, tokens, _, _ = research
    headers = tokens["reviewer"]
    assert client.get(BASE + P1 + "/assessment", headers=headers).status_code == 404
    assert client.get(BASE + P1 + "/assessments", headers=headers).json()["assessments"] == []
    # Backfill AFTER first, then BEFORE. Latest is by cutoff, not insertion time.
    newer = assess(client, tokens, request_id="newer", as_of=AFTER).json()
    older = assess(client, tokens, request_id="older", as_of=BEFORE).json()
    assert client.get(BASE + P1 + "/assessment", headers=headers).json() == newer
    assert client.get(BASE + P1 + "/assessments?limit=1&offset=1", headers=headers).json()["assessments"] == [older]
    assert client.get(BASE + P1 + "/assessments/" + older["run_id"], headers=headers).json() == older
    assert client.get(BASE + P2 + "/assessments/" + older["run_id"], headers=headers).status_code == 404
    assert client.get(BASE + "000123" + "/assessment", headers=headers).status_code == 404
    alerts = client.get(BASE + P1 + "/alerts", headers=headers).json()
    assert alerts["execution_authorized"] is False
    assert alerts["findings"] == newer["response"]["assessment"]["clinical_assessment"]["findings"]
    assert count(factory) == 2


def test_invalid_and_client_supplied_data_rejected(research):
    client, factory, tokens, _, _ = research
    assert assess(client, tokens, as_of="2026-02-30T00:00:00+05:30").status_code == 422
    assert assess(client, tokens, as_of="2026-12-22").status_code == 422
    assert assess(client, tokens, trigger="record_changed").status_code == 422
    assert assess(client, tokens, trigger_event_id="fake").status_code == 422
    assert assess(client, tokens, patient_bundle={}).status_code == 422
    assert assess(client, tokens, policy_profile="other").status_code == 422
    assert assess(client, tokens, member="SYN-C-9999").status_code == 404
    assert assess(client, tokens, member="000123").status_code == 404
    assert count(factory) == 0


def test_delayed_event_reassessment_all_five(research, dataset):
    client, factory, tokens, _, _ = research
    with (dataset / "test_only/replay_cases.csv").open(newline="") as stream:
        cases = list(csv.DictReader(stream))
    assert len(cases) == 5
    for case in cases:
        member, eid = case["member_key"], case["trigger_event_id"]
        response = assess(client, tokens, member=member, request_id="before-" + member,
                          as_of=case["before_as_of"], trigger="record_changed", trigger_event_id=eid)
        assert response.status_code == 422
        assert response.json()["detail"]["code"] == "TRIGGER_NOT_VISIBLE"
        after = assess(client, tokens, member=member, request_id="after-" + member,
                       as_of=case["after_as_of"], trigger="record_changed", trigger_event_id=eid)
        assert after.status_code == 201, after.text
        assert after.json()["trigger_event_id"] == eid
        assert after.json()["response"]["prediction_dispatch_allowed"] is False
    assert count(factory) == 5


def test_assessment_response_tamper_fails_closed(research):
    client, factory, tokens, _, _ = research
    record = assess(client, tokens).json()
    with factory.begin() as session:
        row = session.get(DetectionAssessmentRun, record["run_id"])
        bad = copy.deepcopy(row.response)
        bad["prediction_dispatch_allowed"] = True
        row.response = bad
    assert client.get(BASE + P1 + "/assessment", headers=tokens["reviewer"]).status_code == 503
    assert client.get(BASE + P1 + "/alerts", headers=tokens["reviewer"]).status_code == 503
    assert assess(client, tokens).status_code == 503
    assert count(factory) == 1


def test_full_stage_c_api_parity(research, dataset):
    client, factory, tokens, _, _ = research
    source = read_stage_c(dataset)[2]
    service = DetectionService(engine="langgraph")
    for patient in source["tables"]["patients"]:
        member = patient["patient_id"]
        rid = "api-" + member
        direct = service.assess(dict(interface_version="detection-integration-v1",
                 request_id=rid, patient_id=member, as_of_at=BEFORE,
                 trigger="manual", patient_bundle=synthetic_patient_bundle(source, member)))
        actual = assess(client, tokens, member=member, request_id=rid)
        assert actual.status_code == 201, actual.text
        record = actual.json()
        assert record["response"] == direct
        assert client.get(BASE + member + "/assessment", headers=tokens["reviewer"]).json() == record
    assert count(factory) == 100


def test_downgrade_preserves_phase1(research):
    client, factory, tokens, engine, config = research
    assert assess(client, tokens).status_code == 201
    command.downgrade(config, "0003_detection_canonical_store")
    tables = set(inspect(engine).get_table_names())
    assert "detection_assessments" not in tables
    assert {"detection_imports", "detection_patient_bundles", "patients", "patient_history", "users"} <= tables


def test_local_reviewer_provisioning(research):
    from scripts.provision_research_reviewer import provision
    client, factory, tokens, _, _ = research
    with factory() as session:
        provision(session, "local-reviewer", "synthetic-passphrase")
        with pytest.raises(ValueError):
            provision(session, "local-reviewer", "different-passphrase")
    login = client.post("/api/v1/auth/login", json={"username": "local-reviewer",
                        "password": "synthetic-passphrase"})
    assert login.status_code == 200
    headers = {"Authorization": "Bearer " + login.json()["access_token"]}
    assert client.get("/api/v1/detection/patients", headers=headers).status_code == 403
