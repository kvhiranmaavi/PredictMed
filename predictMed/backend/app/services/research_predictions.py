"""Database-backed use of the existing pinned Stage C runner, never clinical."""
from __future__ import annotations

import copy
import csv
import io
import json
import math
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session
from app.db.models import DetectionImport, DetectionPatientBundle
from app.db.research_prediction_models import StageCRuntimeArtifact, ResearchPredictionRun, ResearchPredictionRecord
from app.services.canonical_store import STAGE_C_MANIFEST, CanonicalStoreError, bundle_digest, digest

RUN_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
IDS = {f"SYN-C-{n:04d}" for n in range(1, 101)}
PROFILE = "rsf-jsn2009-36-research-v1"
CUTOFF = "2026-12-22T23:59:00+05:30"


def require(ok, message):
    if not ok:
        raise CanonicalStoreError(message)


def contracts():
    from agents.stage_c_dispatch import CONTRACT, LOCK
    contract = json.loads(CONTRACT.read_text())
    lock = json.loads(LOCK.read_text())
    require(contract["dataset_manifest_sha256"] == STAGE_C_MANIFEST
            and contract["model_profile"] == lock["profile"] == PROFILE
            and contract["cutoff"] == CUTOFF
            and contract["clinical_dispatch_authorized"] is False,
            "Unexpected research dispatch contract")
    return contract, lock


def expected_files(contract):
    return {"manifest.json": STAGE_C_MANIFEST, **contract["runtime_files"]}


def native_counts(files):
    counts = {}
    for name in ("patients", "baseline", "laboratory_results", "clinical_events"):
        rows = list(csv.DictReader(io.StringIO(files[f"model_input/{name}.csv"].decode("utf-8-sig"))))
        require(all(r["is_synthetic"] == "1" and r["member_key"] in IDS for r in rows),
                "Model input outside synthetic scope")
        if name in ("patients", "baseline"):
            require(len(rows) == 100 and {r["member_key"] for r in rows} == IDS,
                    "Invalid model input member coverage")
        counts[name] = len(rows)
    return counts


def verify_bytes(files, contract):
    expected = expected_files(contract)
    require(set(files) == set(expected), "Runtime artifact set is incomplete")
    for name, data in files.items():
        require(digest(data) == expected[name], "Runtime artifact hash mismatch: " + name)
    return native_counts(files)


def verify_canonical_store(session, files):
    from agents.detection.integration import synthetic_patient_bundle
    source = json.loads(files["canonical/Stage_C_Canonical.json"])
    parent = session.get(DetectionImport, STAGE_C_MANIFEST)
    require(parent is not None and parent.canonical_sha256 == digest(files["canonical/Stage_C_Canonical.json"])
            and parent.patient_count == 100 and parent.event_count == 2190,
            "Import Phase 1 Stage C first")
    rows = session.scalars(select(DetectionPatientBundle).where(
        DetectionPatientBundle.manifest_sha256 == STAGE_C_MANIFEST)).all()
    require({r.member_key for r in rows} == IDS, "Canonical database member set mismatch")
    checksums = {}
    for row in rows:
        expected = synthetic_patient_bundle(source, row.member_key)
        require(row.bundle == expected and row.bundle_sha256 == bundle_digest(expected),
                "Canonical database no longer matches pinned Stage C")
        checksums[row.member_key] = row.bundle_sha256
    return checksums


def _stored_files(session):
    rows = session.scalars(select(StageCRuntimeArtifact).where(
        StageCRuntimeArtifact.manifest_sha256 == STAGE_C_MANIFEST)).all()
    require(all(digest(r.content) == r.sha256 for r in rows), "Stored runtime artifact checksum mismatch")
    return {r.relative_path: r.content for r in rows}


def import_runtime(session: Session, dataset: Path):
    """Store exact locked bytes, including all four model-native CSV inputs."""
    contract, _ = contracts()
    source = Path(dataset)
    files = {name: (source / name).read_bytes() for name in expected_files(contract)}
    counts = verify_bytes(files, contract)
    with session.begin():
        verify_canonical_store(session, files)
        existing = _stored_files(session)
        if existing:
            require(existing == files, "Existing runtime import inconsistent; not overwritten")
            status = "already_imported"
        else:
            for name, raw in files.items():
                session.add(StageCRuntimeArtifact(manifest_sha256=STAGE_C_MANIFEST,
                    relative_path=name, sha256=digest(raw), content=raw))
            status = "imported"
    return {"status": status, "research_only": True, "clinical_dispatch_authorized": False,
            "manifest_sha256": STAGE_C_MANIFEST, "runtime_files": len(files), "native_rows": counts}


def load_runtime(session):
    contract, _ = contracts()
    files = _stored_files(session)
    verify_bytes(files, contract)
    return files, verify_canonical_store(session, files)


def validate_detail(detail):
    """A null score is withheld, never a zero substitute or clinical decision."""
    key = detail["member_key"]
    result = detail["detection"]
    a = result["assessment"]
    decision = detail["research_decision"]
    model = detail["research_model"]
    require(key in IDS and a["patient_id"] == key and a["as_of_at"] == CUTOFF
            and result["research_only"] is True and result["prediction_dispatch_allowed"] is False
            and result["engine"] == "langgraph"
            and "ML_PREDICTION" not in a["routes"]
            and a["prediction_eligibility"]["status"] != "eligible"
            and detail["clinical_dispatch_authorized"] is False
            and decision["clinical_dispatch_authorized"] is False,
            "Unsafe or nonmatching research result")
    if decision["status"] == "withheld":
        require(model is None and bool(decision["reason_codes"]), "Invalid pre-model withholding")
        return "withheld_before_model", None
    require(decision["status"] == "research_dispatch_ready" and not decision["reason_codes"]
            and model is not None and model["research_only"] is True
            and model["clinical_dispatch_authorized"] is False
            and model["score_source"] == "verified_stage_c_model_cli_invoked_in_this_run",
            "Invalid selected model state")
    risk = model["research_risk_12m"]
    status = model["model_eligibility"]
    require((risk is None and status != "research_scored") or
            (type(risk) in (float, int) and math.isfinite(risk) and 0 <= risk <= 1 and status == "research_scored"),
            "Invalid research risk")
    return status, risk


def validate_outputs(summary, details, replays, contract, lock):
    require(summary["research_only"] is True and summary["clinical_dispatch_authorized"] is False
            and summary["clinical_dispatches"] == 0 and summary["contract"] == contract["contract_version"]
            and summary["dataset_manifest_sha256"] == STAGE_C_MANIFEST
            and summary["model_artifact_hashes"] == lock["model_files"]
            and summary["assessments"] == len(details) == 100
            and {d["member_key"] for d in details} == IDS, "Invalid research batch identity")
    states = [validate_detail(d) for d in details]
    selected = sum(d["research_model"] is not None for d in details)
    scored = sum(risk is not None for _, risk in states)
    require(summary["research_selected"] == selected and summary["research_scored"] == scored
            and summary["withheld_before_model"] == 100-selected
            and summary["withheld_after_model"] == selected-scored
            and summary["model_cli_invocations"] == int(selected > 0)
            and summary["layer1_preflight_invocations"] == 1, "Research counts do not reconcile")
    require(len(replays) == summary["reassessed_members"]
            and len({r["member_key"] for r in replays}) == len(replays)
            and sum(len(r["newly_visible_event_ids"]) for r in replays) == summary["newly_visible_events"]
            and all(r["member_key"] in IDS and r["model_reinvoked"] is False
                    and r["clinical_dispatch_authorized"] is False
                    and r["after_detection"]["research_only"] is True
                    and r["after_detection"]["prediction_dispatch_allowed"] is False
                    and r["after_detection"]["assessment"]["patient_id"] == r["member_key"]
                    for r in replays), "Invalid late event replay")
    return states


def dispatch_from_database(session: Session, run_id: str, ml_root: Path, ml_python: Path,
                           models: Path, *, confirm_research=False):
    """Run the original Stage C orchestration from DB bytes; commit only success."""
    from agents.stage_c_dispatch import run
    require(confirm_research is True and bool(RUN_ID.fullmatch(run_id)),
            "Explicit research confirmation and valid run ID required")
    contract, lock = contracts()
    with session.begin():
        require(session.get(ResearchPredictionRun, run_id) is None, "Run ID already exists; choose a new ID")
        files, checksums = load_runtime(session)
    with tempfile.TemporaryDirectory(prefix="predictmed-db-stage-c-") as temp:
        root = Path(temp)
        source = root / "db_release"
        for name, raw in files.items():
            path = source / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
        output = root / "output"
        # Existing code performs hash locking, Layer 1, visibility and automatic
        # selection, and invokes the real owner-supplied CLI on selected only.
        summary = run(source, ml_root, models, ml_python, output,
                      engine="langgraph", confirm_research=True)
        details = json.loads((output / "Detection_Assessments.json").read_text())
        replays = json.loads((output / "Reassessment_Log.json").read_text())
        require(summary == json.loads((output / "Integration_Summary.json").read_text()),
                "Published batch summary mismatch")
        states = validate_outputs(summary, details, replays, contract, lock)
    with session.begin():
        # Recheck source after running subprocesses, before publishing.
        current_files, current_checksums = load_runtime(session)
        require(current_files == files and current_checksums == checksums, "Input changed during dispatch")
        require(session.get(ResearchPredictionRun, run_id) is None, "Run ID already exists")
        session.add(ResearchPredictionRun(run_id=run_id, manifest_sha256=STAGE_C_MANIFEST,
            model_profile=PROFILE, recorded_at=datetime.now(timezone.utc).isoformat(timespec="microseconds"),
            summary=summary, summary_sha256=bundle_digest(summary),
            reassessments=replays, reassessments_sha256=bundle_digest(replays)))
        session.flush()
        for detail, (status, risk) in zip(details, states):
            a = detail["detection"]["assessment"]
            key = detail["member_key"]
            session.add(ResearchPredictionRecord(run_id=run_id, member_key=key,
                manifest_sha256=STAGE_C_MANIFEST, assessment_id=a["assessment_id"],
                snapshot_hash=a["snapshot_hash"], bundle_sha256=checksums[key],
                status=status, risk_12m=risk, detail=detail, detail_sha256=bundle_digest(detail)))
    return {"run_id": run_id, **summary}


def run_envelope(row):
    require(row.manifest_sha256 == STAGE_C_MANIFEST and row.model_profile == PROFILE
            and bundle_digest(row.summary) == row.summary_sha256
            and bundle_digest(row.reassessments) == row.reassessments_sha256
            and row.summary.get("research_only") is True
            and row.summary.get("clinical_dispatch_authorized") is False,
            "Research run integrity failure")
    return {"run_id": row.run_id, "recorded_at": row.recorded_at,
            "model_profile": row.model_profile, "summary": copy.deepcopy(row.summary)}


def get_run(session, run_id=None):
    if run_id is None:
        row = session.scalar(select(ResearchPredictionRun).where(
            ResearchPredictionRun.manifest_sha256 == STAGE_C_MANIFEST).order_by(
            ResearchPredictionRun.recorded_at.desc(), ResearchPredictionRun.run_id.desc()).limit(1))
    else:
        row = session.get(ResearchPredictionRun, run_id)
    if row is None:
        raise KeyError("Research prediction run not found")
    return run_envelope(row)


def record_envelope(row):
    require(row.manifest_sha256 == STAGE_C_MANIFEST and bundle_digest(row.detail) == row.detail_sha256,
            "Research prediction record integrity failure")
    status, risk = validate_detail(row.detail)
    a = row.detail["detection"]["assessment"]
    require(row.member_key == row.detail["member_key"] and row.assessment_id == a["assessment_id"]
            and row.snapshot_hash == a["snapshot_hash"] and row.status == status and row.risk_12m == risk,
            "Research prediction metadata mismatch")
    return {"run_id": row.run_id, "member_key": row.member_key, "assessment_id": row.assessment_id,
            "snapshot_hash": row.snapshot_hash, "bundle_sha256": row.bundle_sha256,
            "research_status": status, "research_risk_12m": risk, "research_only": True,
            "clinical_dispatch_authorized": False, "detail": copy.deepcopy(row.detail)}


def get_prediction(session, member_key, run_id=None):
    if member_key not in IDS:
        raise KeyError("Research member not found")
    run = get_run(session, run_id)
    row = session.get(ResearchPredictionRecord, (run["run_id"], member_key))
    if row is None:
        raise KeyError("Research prediction record not found")
    return record_envelope(row)


def list_records(session, run_id, offset, limit):
    get_run(session, run_id)
    rows = session.scalars(select(ResearchPredictionRecord).where(
        ResearchPredictionRecord.run_id == run_id).order_by(
        ResearchPredictionRecord.member_key).offset(offset).limit(limit))
    return [record_envelope(row) for row in rows]
