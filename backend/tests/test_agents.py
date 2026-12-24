from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy import select

from app.api.auth import current_user
from app.agents.care_prioritization import coordinate_patient_review
from app.agents.ckd_risk_analysis import CKDRiskAnalysisAgent
from app.agents.clinical_reasoning import clinical_information_support
from app.agents.explanation_reporting import ExplanationReportingAgent
from app.agents.patient_data_analysis import PatientDataAnalysisAgent
from app.schemas.agents import PatientDataAnalysisOutput
from app.services.general_agent_orchestrator import GeneralAgentOrchestrator
from app.db import Base, get_db
from app.db.models import AgentExecution, AuditEvent, OrchestrationRun, UserAccount
from app.main import app
from app.services.patient_service import PatientService


def patient_record(**updates):
    record = {
        "member_key": "R000001",
        "gender": 1,
        "age": 55,
        "SBP": 120.0,
        "BMI": 25.0,
        "Hb": 13.0,
        "Alb": 4.0,
        "Cr": 1.0,
        "UPCR": 0.2,
        "hypertension": 0,
        "prevalence of CVD": 0,
        "diabetes": 0,
        "use of RAASi": 0,
        "use of CCB": 0,
        "use of diuretics": 0,
        "urinary occult blood": 0.0,
    }
    record.update(updates)
    return record


class StubPatientService:
    def __init__(self, record=None, history=None, error=None):
        self.record = record if record is not None else patient_record()
        self.history = history if history is not None else [
            {"member_key": "R000001", "visit_month": month, "egfr": egfr, "equation_evidence": "JSN2009"}
            for month, egfr in ((0, 72.0), (6, 69.5), (12, 66.0))
        ]
        self.error = error

    def get_patient(self, patient_id):
        if self.error:
            raise self.error
        return self.record if self.record["member_key"] == patient_id else None

    def get_history(self, patient_id):
        return self.history


@pytest.fixture
def db_session():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    with factory.begin() as session:
        session.add(UserAccount(username="orchestration-test", password_hash="unused", role="doctor"))
    with factory() as session:
        yield session
    engine.dispose()


def test_patient_data_analysis_reports_observations_and_missing_inconsistent_values():
    agent = PatientDataAnalysisAgent(StubPatientService(
        record=patient_record(Alb=None, Cr=0, hypertension=3),
        history=[
            {"member_key": "R000001", "visit_month": 0, "egfr": 70.0, "equation_evidence": "JSN2009"},
            {"member_key": "R000001", "visit_month": 6, "egfr": float("nan"), "equation_evidence": "JSN2009"},
        ],
    ))
    result = agent.analyze("R000001")
    assert isinstance(result, PatientDataAnalysisOutput)
    assert "Alb" in result.missing_fields
    codes = {issue.code for issue in result.inconsistent_fields}
    assert {"invalid_nonpositive_or_negative_value", "unsupported_flag_code", "invalid_egfr_value"} <= codes
    assert result.observations[0].observed_on is None
    assert result.observations[0].provenance == "JSN2009"
    assert any("Calendar observation dates" in item for item in result.limitations)


def test_patient_data_analysis_rejects_unknown_patient():
    with pytest.raises(LookupError):
        PatientDataAnalysisAgent(StubPatientService()).analyze("R999999")


def test_clinical_information_support_validates_source_analysis():
    analysis = PatientDataAnalysisAgent(StubPatientService()).analyze("R000001")
    result = clinical_information_support(analysis)
    assert result.findings[0].code == "recorded_history_summary"
    assert "calendar_dates_unavailable" in result.review_flags
    assert result.diagnosis_or_treatment_provided is False
    assert all(finding.sources for finding in result.findings)


def test_care_coordination_outputs_proposals_without_actions():
    analysis = PatientDataAnalysisAgent(StubPatientService(record=patient_record(Alb=None))).analyze("R000001")
    support = clinical_information_support(analysis)
    result = coordinate_patient_review(analysis, support)
    assert {item.kind for item in result.suggestions} == {
        "review_record_completeness", "review_observation_provenance"
    }
    assert all(item.status == "proposed" and not item.completed for item in result.suggestions)
    assert result.assignments_changed is False
    assert result.clinical_actions_taken is False


def test_explanation_report_separates_observations_from_generated_text_and_model_output():
    analysis = PatientDataAnalysisAgent(StubPatientService()).analyze("R000001")
    support = clinical_information_support(analysis)
    care = coordinate_patient_review(analysis, support)
    report = ExplanationReportingAgent().explain("R000001", analysis, support, care, "skipped")
    assert report.observed_information
    assert report.generated_summaries
    assert "Synthetic B000-B011" in report.research_model_output
    assert "No verified SHAP" in report.feature_explanation
    assert report.clinical_claims_made is False


def test_orchestrator_uses_fixed_order_skips_live_risk_and_returns_partial_result(db_session):
    service = GeneralAgentOrchestrator(StubPatientService())
    result = service.run(
        "R000001",
        [
            "explanation_reporting", "care_coordination", "clinical_information_support",
            "ckd_risk_analysis", "patient_data_analysis",
        ],
        "orchestration-test",
        db_session,
    )
    assert [execution.agent for execution in result.executions] == [
        "patient_data_analysis", "ckd_risk_analysis", "clinical_information_support",
        "care_coordination", "explanation_reporting",
    ]
    statuses = {execution.agent: execution.status for execution in result.executions}
    assert statuses == {
        "patient_data_analysis": "success",
        "ckd_risk_analysis": "skipped",
        "clinical_information_support": "success",
        "care_coordination": "success",
        "explanation_reporting": "success",
    }
    assert result.status == "partial"
    assert result.report and result.clinical_prediction_available is False
    assert result.executions[1].output["risk_12m"] is None
    run = db_session.get(OrchestrationRun, result.run_id)
    assert run.status == "partial"
    assert run.requesting_user == "orchestration-test"
    records = db_session.scalars(select(AgentExecution).where(AgentExecution.run_id == result.run_id)).all()
    assert len(records) == 5
    assert all(row.status in {"success", "skipped"} for row in records)
    assert all(row.duration_ms is not None for row in records)
    assert db_session.scalars(select(AuditEvent).where(AuditEvent.run_id == result.run_id)).all()
    assert "R000001" not in str([row.output_summary for row in records])


def test_orchestrator_skips_unselected_components(db_session):
    result = GeneralAgentOrchestrator(StubPatientService()).run(
        "R000001", ["patient_data_analysis", "explanation_reporting"], "orchestration-test", db_session
    )
    statuses = {execution.agent: execution.status for execution in result.executions}
    assert statuses["patient_data_analysis"] == "success"
    assert statuses["explanation_reporting"] == "success"
    assert statuses["clinical_information_support"] == "skipped"
    assert statuses["care_coordination"] == "skipped"
    assert statuses["ckd_risk_analysis"] == "skipped"
    assert result.status == "success"


def test_orchestrator_records_component_failure_and_returns_partial_report(db_session):
    service = GeneralAgentOrchestrator(StubPatientService(error=RuntimeError("private row detail")))
    result = service.run(
        "R000001", ["patient_data_analysis", "clinical_information_support", "explanation_reporting"],
        "orchestration-test", db_session,
    )
    statuses = {execution.agent: execution.status for execution in result.executions}
    assert statuses["patient_data_analysis"] == "failed"
    assert statuses["clinical_information_support"] == "skipped"
    assert statuses["explanation_reporting"] == "success"
    assert result.executions[0].reason == "component_failed"
    assert "private row detail" not in str(result.model_dump())
    assert result.status == "partial"


def test_synthetic_fixture_score_never_attaches_to_patient_service_record(db_session):
    result = GeneralAgentOrchestrator(StubPatientService(record=patient_record(member_key="B000"))).run(
        "B000", ["patient_data_analysis", "ckd_risk_analysis", "explanation_reporting"],
        "orchestration-test", db_session,
    )
    risk = next(item for item in result.executions if item.agent == "ckd_risk_analysis")
    assert risk.status == "skipped"
    assert risk.output["risk_12m"] is None
    assert result.report.research_model_output.startswith("Skipped:")


def test_ckd_risk_agent_reuses_cached_research_service_and_rejects_other_ids():
    class CachedResearchService:
        ready = True

        def __init__(self):
            self.calls = []

        def get_fixture_prediction(self, member_key):
            self.calls.append(member_key)
            return {
                "member_key": member_key,
                "eligibility": "research_scored",
                "as_of": "2026-01-01",
                "risk_12m": 0.1,
                "survival_at_12m": 0.9,
                "prediction_window": "research fixture window",
                "computed_at": "2026-01-01T00:00:00+00:00",
                "synthetic_fixture": True,
                "research_only": True,
                "not_clinically_validated": True,
            }

    cached = CachedResearchService()
    agent = CKDRiskAnalysisAgent(cached)
    result = agent.score_research_fixture("B000")
    assert result.risk_12m == 0.1
    assert cached.calls == ["B000"]
    with pytest.raises(ValueError):
        agent.score_research_fixture("R000001")
    patient_result = CKDRiskAnalysisAgent.for_patient("B000")
    assert patient_result.risk_12m is None
    assert patient_result.status == "unavailable_for_clinical_patient"


@pytest.fixture(scope="module")
def agent_api_client():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    with factory.begin() as session:
        for role in ("doctor", "admin", "analyst"):
            session.add(UserAccount(username=f"phase3-{role}", password_hash="unused", role=role))

    def session_override():
        with factory() as session:
            yield session

    app.dependency_overrides[get_db] = session_override
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()
    engine.dispose()


def patient_id_from_service():
    return PatientService().list_patients(0, 1)[0]["member_key"]


def test_patient_orchestrator_requires_authentication(agent_api_client):
    app.dependency_overrides.pop(current_user, None)
    response = agent_api_client.post(
        f"/api/v1/agents/patients/{patient_id_from_service()}/analysis", json={}
    )
    assert response.status_code == 401


@pytest.mark.parametrize("role", ["doctor", "admin"])
def test_patient_orchestrator_authorizes_doctor_and_admin(agent_api_client, role):
    app.dependency_overrides[current_user] = lambda: SimpleNamespace(role=role, username=f"phase3-{role}")
    response = agent_api_client.post(
        f"/api/v1/agents/patients/{patient_id_from_service()}/analysis", json={}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "partial"
    assert body["research_only"] is True
    assert body["clinical_prediction_available"] is False
    assert [row["agent"] for row in body["executions"]] == [
        "patient_data_analysis", "ckd_risk_analysis", "clinical_information_support",
        "care_coordination", "explanation_reporting",
    ]
    assert body["executions"][0]["status"] == "success"
    assert body["executions"][1]["status"] == "skipped"
    assert body["executions"][2]["status"] == "success"
    assert body["executions"][3]["status"] == "success"
    assert body["executions"][4]["status"] == "success"
    assert body["report"]["research_model_output"].startswith("Skipped:")
    assert body["report"]["feature_explanation"].startswith("No verified SHAP")


def test_patient_orchestrator_denies_analyst(agent_api_client):
    app.dependency_overrides[current_user] = lambda: SimpleNamespace(role="analyst", username="phase3-analyst")
    response = agent_api_client.post(
        f"/api/v1/agents/patients/{patient_id_from_service()}/analysis", json={}
    )
    assert response.status_code == 403


def test_patient_orchestrator_validates_component_selection_and_patient_id(agent_api_client):
    app.dependency_overrides[current_user] = lambda: SimpleNamespace(role="doctor", username="phase3-doctor")
    path = "/api/v1/agents/patients/not-a-real-member/analysis"
    invalid = agent_api_client.post(path, json={"components": ["unknown_agent"]})
    assert invalid.status_code == 422
    duplicate = agent_api_client.post(
        f"/api/v1/agents/patients/{patient_id_from_service()}/analysis",
        json={"components": ["patient_data_analysis", "patient_data_analysis"]},
    )
    assert duplicate.status_code == 422
    missing = agent_api_client.post(path, json={})
    assert missing.status_code == 404


def test_run_read_routes_enforce_ownership_and_admin_access(agent_api_client):
    app.dependency_overrides[current_user] = lambda: SimpleNamespace(role="doctor", username="phase3-doctor")
    created = agent_api_client.post(
        f"/api/v1/agents/patients/{patient_id_from_service()}/analysis",
        json={"components": ["patient_data_analysis"]},
    )
    assert created.status_code == 200
    run_id = created.json()["run_id"]
    own = agent_api_client.get("/api/v1/agents/runs")
    assert own.status_code == 200 and any(row["run_id"] == run_id for row in own.json())
    assert agent_api_client.get(f"/api/v1/agents/runs/{run_id}").status_code == 200
    executions = agent_api_client.get(f"/api/v1/agents/runs/{run_id}/executions")
    audit = agent_api_client.get(f"/api/v1/agents/runs/{run_id}/audit")
    assert executions.status_code == 200 and len(executions.json()) == 1
    assert audit.status_code == 200 and len(audit.json()) >= 3

    app.dependency_overrides[current_user] = lambda: SimpleNamespace(role="doctor", username="phase3-other-doctor")
    assert agent_api_client.get(f"/api/v1/agents/runs/{run_id}").status_code == 404
    assert agent_api_client.get("/api/v1/agents/runs").json() == []

    app.dependency_overrides[current_user] = lambda: SimpleNamespace(role="admin", username="phase3-admin")
    assert any(row["run_id"] == run_id for row in agent_api_client.get("/api/v1/agents/runs").json())

    app.dependency_overrides[current_user] = lambda: SimpleNamespace(role="analyst", username="phase3-analyst")
    assert agent_api_client.get("/api/v1/agents/runs").status_code == 403
    assert agent_api_client.get(f"/api/v1/agents/runs/{run_id}").status_code == 403


def test_persistence_failure_never_returns_success(db_session, monkeypatch):
    from app.services import orchestration_persistence

    original = orchestration_persistence.OrchestrationPersistence.finish_execution

    def fail_finish(*args, **kwargs):
        raise orchestration_persistence.OrchestrationPersistenceError("test persistence failure")

    monkeypatch.setattr(orchestration_persistence.OrchestrationPersistence, "finish_execution", fail_finish)
    with pytest.raises(orchestration_persistence.OrchestrationPersistenceError):
        GeneralAgentOrchestrator(StubPatientService()).run(
            "R000001", ["patient_data_analysis"], "orchestration-test", db_session
        )
    db_session.expire_all()
    run = db_session.scalars(select(OrchestrationRun)).one()
    assert run.status == "failed"
    assert run.error_summary == "persistence_failure"
    monkeypatch.setattr(orchestration_persistence.OrchestrationPersistence, "finish_execution", original)
