"""Actual Alembic + SQLAlchemy integration tests against a disposable database."""
import copy
import csv
import json
import os
import shutil
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.orm import Session

from app.db.models import DetectionImport, DetectionPatientBundle, UserAccount
from app.services.canonical_store import (
    STAGE_C_MANIFEST, CanonicalStoreError, import_stage_c,
    load_patient_bundle, assess_imported_patient, read_stage_c,
)
from agents.detection.integration import DetectionService, IntegrationError, synthetic_patient_bundle

CUTOFF = "2026-12-22T23:59:00+05:30"
BACKEND = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def dataset():
    path = os.environ.get("PREDICTMED_STAGE_C_DATASET")
    if not path:
        pytest.skip("Set PREDICTMED_STAGE_C_DATASET to the pinned Stage C fixture")
    return Path(path)


@pytest.fixture()
def migrated(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'research.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    config = Config(str(BACKEND / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND / "migrations"))
    command.upgrade(config, "0002_users")
    engine = create_engine(url)
    with Session(engine) as session, session.begin():
        session.add(UserAccount(username="legacy-user", password_hash="test-only", role="analyst"))
    command.upgrade(config, "head")
    yield engine, config
    engine.dispose()


def test_additive_migration_and_downgrade(migrated):
    engine, config = migrated
    assert {"patients", "patient_history", "users", "detection_imports",
            "detection_patient_bundles"} <= set(inspect(engine).get_table_names())
    with Session(engine) as session:
        assert session.get(UserAccount, "legacy-user").role == "analyst"
    command.downgrade(config, "0002_users")
    assert "detection_imports" not in inspect(engine).get_table_names()
    with Session(engine) as session:
        assert session.get(UserAccount, "legacy-user") is not None


def test_roundtrip_every_patient_and_idempotence(migrated, dataset):
    engine, _ = migrated
    data = read_stage_c(dataset)[2]
    with Session(engine) as session:
        first = import_stage_c(session, dataset)
        second = import_stage_c(session, dataset)
        assert first["status"] == "imported"
        assert second["status"] == "already_imported"
        assert first["patients"] == 100 and first["events"] == 2190
        rows = session.scalars(select(DetectionPatientBundle)).all()
        assert len(rows) == 100
        for patient in data["tables"]["patients"]:
            pid = patient["patient_id"]
            assert load_patient_bundle(session, pid) == synthetic_patient_bundle(data, pid)
        assert session.get(UserAccount, "legacy-user") is not None
        assert session.get(DetectionImport, STAGE_C_MANIFEST).patient_count == 100


def test_input_tamper_atomic_rejection(migrated, dataset, tmp_path):
    engine, _ = migrated
    corrupt = tmp_path / "corrupt"
    (corrupt / "canonical").mkdir(parents=True)
    shutil.copy(dataset / "manifest.json", corrupt)
    (corrupt / "canonical/Stage_C_Canonical.json").write_text("{}")
    with Session(engine) as session:
        with pytest.raises(CanonicalStoreError):
            import_stage_c(session, corrupt)
        assert session.scalars(select(DetectionImport)).all() == []
        assert session.scalars(select(DetectionPatientBundle)).all() == []


def test_scope_and_tamper_rejected(migrated, dataset):
    engine, _ = migrated
    with Session(engine) as session:
        import_stage_c(session, dataset)
        with pytest.raises(CanonicalStoreError):
            load_patient_bundle(session, "000123")
        with pytest.raises(KeyError):
            load_patient_bundle(session, "SYN-C-9999")
        row = session.get(DetectionPatientBundle, (STAGE_C_MANIFEST, "SYN-C-0001"))
        altered = copy.deepcopy(row.bundle)
        altered["tables"]["patients"][0]["birth_date"] = "1980-01-01"
        row.bundle = altered
        session.commit()
        with pytest.raises(CanonicalStoreError):
            load_patient_bundle(session, "SYN-C-0001")
        session.rollback()
        with pytest.raises(CanonicalStoreError):
            import_stage_c(session, dataset)


def test_langgraph_assessments_match_direct_source_all_100(migrated, dataset):
    engine, _ = migrated
    data = read_stage_c(dataset)[2]
    service = DetectionService(engine="langgraph")
    with Session(engine) as session:
        import_stage_c(session, dataset)
        for patient in data["tables"]["patients"]:
            pid = patient["patient_id"]
            request_id = "research-" + pid
            direct = service.assess(dict(interface_version="detection-integration-v1",
                    request_id=request_id, patient_id=pid, as_of_at=CUTOFF,
                    trigger="manual", patient_bundle=synthetic_patient_bundle(data, pid)))
            stored = assess_imported_patient(session, service, member_key=pid,
                            as_of_at=CUTOFF, request_id=request_id)
            assert stored == direct
            assert stored["prediction_dispatch_allowed"] is False


def test_all_five_late_events_replay(migrated, dataset):
    engine, _ = migrated
    service = DetectionService(engine="langgraph")
    data = read_stage_c(dataset)[2]
    # Test-only fixture metadata remains outside the imported database.
    with (dataset / "test_only/replay_cases.csv").open(newline="") as handle:
        cases = list(csv.DictReader(handle))
    assert len(cases) == 5
    with Session(engine) as session:
        import_stage_c(session, dataset)
        for case in cases:
            pid, eid = case["member_key"], case["trigger_event_id"]
            with pytest.raises(IntegrationError) as err:
                assess_imported_patient(session, service, member_key=pid,
                    as_of_at=case["before_as_of"], request_id="before",
                    trigger="record_changed", trigger_event_id=eid)
            assert err.value.code == "TRIGGER_NOT_VISIBLE"
            result = assess_imported_patient(session, service, member_key=pid,
                as_of_at=case["after_as_of"], request_id="after",
                trigger="record_changed", trigger_event_id=eid)
            assert result == service.assess(dict(interface_version="detection-integration-v1",
                request_id="after", patient_id=pid, as_of_at=case["after_as_of"],
                trigger="record_changed", trigger_event_id=eid,
                patient_bundle=synthetic_patient_bundle(data,pid)))
            assert result["prediction_dispatch_allowed"] is False
