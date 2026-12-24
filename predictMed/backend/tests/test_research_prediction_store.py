"""Phase 3 database and real, pinned Stage C model integration."""
import copy
import json
import math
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
from app.db.models import DetectionPatientBundle, UserAccount
from app.db.research_prediction_models import (
    StageCRuntimeArtifact, ResearchPredictionRun, ResearchPredictionRecord)
from app.main import app
from app.services.canonical_store import STAGE_C_MANIFEST, CanonicalStoreError, import_stage_c
from app.services.research_predictions import (
    import_runtime, load_runtime, dispatch_from_database, get_prediction, get_run, list_records)

BACKEND = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def dataset():
    path = os.environ.get("PREDICTMED_STAGE_C_DATASET")
    if not path:
        pytest.skip("Set PREDICTMED_STAGE_C_DATASET")
    return Path(path)


@pytest.fixture()
def database(tmp_path, monkeypatch, dataset):
    url = f"sqlite:///{tmp_path/'phase3.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    config = Config(str(BACKEND/"alembic.ini"))
    config.set_main_option("script_location", str(BACKEND/"migrations"))
    command.upgrade(config, "0004_detection_assessments")
    engine = create_engine(url)
    with Session(engine) as s:
        import_stage_c(s, dataset)
    with Session(engine) as s, s.begin():
        s.add(UserAccount(username="reviewer", role="doctor", password_hash=auth.hash_password("test-local-password")))
    command.upgrade(config, "head")
    factory = sessionmaker(engine, expire_on_commit=False)
    yield factory, engine, config
    engine.dispose()


def count(session, table):
    return session.scalar(select(func.count()).select_from(table))


def test_runtime_import_exact_bytes_and_repeat(database, dataset):
    factory, _, _ = database
    with factory() as s:
        first = import_runtime(s, dataset)
        assert first["native_rows"] == {"patients":100,"baseline":100,"laboratory_results":1175,"clinical_events":6}
        assert first["status"] == "imported" and first["runtime_files"] == 7
        assert import_runtime(s,dataset)["status"] == "already_imported"
        files, checksums = load_runtime(s)
        assert len(checksums) == 100
        assert all(raw == (dataset/name).read_bytes() for name,raw in files.items())
        assert all("test_only" not in name for name in files)
        assert count(s, StageCRuntimeArtifact) == 7


def test_missing_or_tampered_runtime_refused(database, dataset):
    factory, _, _ = database
    with factory() as s:
        with pytest.raises(CanonicalStoreError):
            load_runtime(s)
        s.rollback()
        import_runtime(s, dataset)
        row = s.get(StageCRuntimeArtifact, (STAGE_C_MANIFEST,"model_input/baseline.csv"))
        row.content += b"\n"
        s.commit()
        with pytest.raises(CanonicalStoreError):
            load_runtime(s)
        s.rollback()
        with pytest.raises(CanonicalStoreError):
            import_runtime(s, dataset)


def test_canonical_mismatch_refused(database, dataset):
    factory,_,_ = database
    with factory() as s:
        import_runtime(s,dataset)
        row = s.get(DetectionPatientBundle,(STAGE_C_MANIFEST,"SYN-C-0001"))
        changed = copy.deepcopy(row.bundle)
        changed["tables"]["patients"][0]["birth_date"] = "1980-01-01"
        row.bundle = changed
        s.commit()
        with pytest.raises(CanonicalStoreError):
            load_runtime(s)


def test_missing_ml_artifact_and_no_confirmation_publish_nothing(database,dataset,tmp_path):
    factory,_,_ = database
    with factory() as s:
        import_runtime(s,dataset)
        for explicit in (False, True):
            with pytest.raises(ValueError):
                dispatch_from_database(s,"missing-model",tmp_path,tmp_path/"does-not-exist",tmp_path,
                                       confirm_research=explicit)
            assert count(s, ResearchPredictionRun) == count(s, ResearchPredictionRecord) == 0
            s.rollback()


def test_downgrade_preserves_existing_stores(database,dataset):
    factory,engine,config=database
    with factory() as s:
        import_runtime(s,dataset)
    command.downgrade(config,"0004_detection_assessments")
    tables=set(inspect(engine).get_table_names())
    assert {"detection_imports","detection_patient_bundles","detection_assessments","users"} <= tables
    assert not {"stage_c_runtime_artifacts","research_prediction_runs","research_prediction_records"} & tables
    with factory() as s:
        assert count(s, DetectionPatientBundle)==100


def test_real_db_dispatch_parity_and_authenticated_api(database,dataset,monkeypatch):
    names=("PREDICTMED_ML_ROOT","PREDICTMED_ML_PYTHON","PREDICTMED_ML_MODELS","PREDICTMED_STAGE_C_REFERENCE")
    if not all(os.environ.get(n) for n in names):
        pytest.skip("Set all four ML and reference paths to run real inference parity")
    mlroot,mlpython,models,ref=map(lambda n:Path(os.environ[n]),names)
    reference=json.loads((ref/"Detection_Assessments.json").read_text())
    reference_summary=json.loads((ref/"Integration_Summary.json").read_text())
    factory,_,_=database
    with factory() as s:
        import_runtime(s,dataset)
        result=dispatch_from_database(s,"db-research-test",mlroot,mlpython,models,confirm_research=True)
        assert {k:v for k,v in result.items() if k!="run_id"}==reference_summary
        assert result["assessments"]==100 and result["research_scored"]==40
        assert result["withheld_before_model"]==60 and result["clinical_dispatches"]==0
        assert count(s,ResearchPredictionRecord)==100 and count(s,ResearchPredictionRun)==1
        expected={r["member_key"]:r for r in reference}
        actual=list_records(s,"db-research-test",0,100)
        for record in actual:
            other=expected[record["member_key"]]
            assert record["detail"]["detection"]==other["detection"]
            assert record["detail"]["research_decision"]==other["research_decision"]
            assert record["detail"]["layer1"]==other["layer1"]
            risk=record["research_risk_12m"]
            correct=other["research_model"]["research_risk_12m"] if other["research_model"] else None
            assert (risk is None and correct is None) or (
                risk is not None and correct is not None and math.isclose(risk,correct,rel_tol=0,abs_tol=1e-9))
        assert sum(r["research_risk_12m"] is None for r in actual)==60
        s.rollback()
        with pytest.raises(CanonicalStoreError):
            dispatch_from_database(s,"db-research-test",mlroot,mlpython,models,confirm_research=True)
    def db():
        with factory() as s:
            yield s
    app.dependency_overrides[get_db]=db
    monkeypatch.setattr(auth,"JWT_SECRET","test-phase3-research-only")
    monkeypatch.setenv("PREDICTMED_ENABLE_RESEARCH_DETECTION","1")
    monkeypatch.setenv("PREDICTMED_RESEARCH_REVIEWERS","reviewer")
    try:
        with TestClient(app) as client:
            endpoint="/api/v1/predictions/research-runs/latest"
            assert client.get(endpoint).status_code==401
            token=client.post("/api/v1/auth/login",json={"username":"reviewer","password":"test-local-password"}).json()["access_token"]
            headers={"Authorization":"Bearer "+token}
            assert client.get(endpoint,headers=headers).json()["summary"]==reference_summary
            page=client.get("/api/v1/predictions/research-runs/db-research-test/records?limit=100",headers=headers)
            assert page.status_code==200 and len(page.json()["records"])==100
            assert client.get("/api/v1/patients/000123/prediction",headers=headers).status_code==404
            for record in (next(r for r in actual if r["research_risk_12m"] is not None),
                           next(r for r in actual if r["research_risk_12m"] is None)):
                path="/api/v1/patients/"+record["member_key"]+"/prediction"
                assert client.get(path,headers=headers).json()==record
            with factory.begin() as s:
                row=s.get(ResearchPredictionRecord,("db-research-test",actual[0]["member_key"]))
                changed=copy.deepcopy(row.detail)
                changed["clinical_dispatch_authorized"]=True
                row.detail=changed
            assert client.get("/api/v1/patients/"+actual[0]["member_key"]+"/prediction",headers=headers).status_code==503
    finally:
        app.dependency_overrides.clear()
