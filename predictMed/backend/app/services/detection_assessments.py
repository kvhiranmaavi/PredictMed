"""Server-side assessment orchestration and append-only research persistence."""
from __future__ import annotations

import copy
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import DetectionAssessmentRun, DetectionPatientBundle
from app.schemas.detection import AssessmentRequest
from app.services.canonical_store import (
    STAGE_C_MANIFEST, bundle_digest, load_patient_bundle, CanonicalStoreError,
)


class RequestConflict(ValueError):
    pass


class AssessmentRejected(ValueError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def utc_timestamp(value: str) -> str:
    try:
        instant = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if instant.utcoffset() is None:
            raise ValueError
        return instant.astimezone(timezone.utc).isoformat(timespec="microseconds")
    except (ValueError, OverflowError):
        raise AssessmentRejected("INVALID_AS_OF_AT") from None


def run_response(row: DetectionAssessmentRun) -> dict:
    """Verify persisted checksum and scope before any response is exposed."""
    response = row.response
    if bundle_digest(response) != row.response_sha256:
        raise CanonicalStoreError("Stored assessment integrity check failed")
    a = response.get("assessment", {})
    if (response.get("research_only") is not True
        or response.get("prediction_dispatch_allowed") is not False
        or response.get("request_id") != row.request_id
        or response.get("engine") != "langgraph"
        or response.get("trigger") != row.trigger
        or a.get("patient_id") != row.member_key
        or a.get("assessment_id") != row.assessment_id
        or a.get("snapshot_hash") != row.snapshot_hash
        or a.get("rule_version") != row.rule_version
        or utc_timestamp(a["as_of_at"]) != row.as_of_utc
        or "ML_PREDICTION" in a.get("routes", [])
        or a.get("prediction_eligibility", {}).get("status") == "eligible"):
        raise CanonicalStoreError("Stored assessment metadata is inconsistent")
    return {"run_id": row.run_id, "member_key": row.member_key,
            "manifest_sha256": row.manifest_sha256, "bundle_sha256": row.bundle_sha256,
            "requested_by": row.requested_by, "recorded_at": row.recorded_at,
            "trigger_event_id": row.trigger_event_id, "response": copy.deepcopy(response)}


def _existing(session: Session, actor: str, request_id: str):
    return session.scalar(select(DetectionAssessmentRun).where(
        DetectionAssessmentRun.requested_by == actor,
        DetectionAssessmentRun.request_id == request_id))


def _replay(row: DetectionAssessmentRun, fingerprint: str):
    if row.request_sha256 != fingerprint:
        raise RequestConflict("Request ID already used with different inputs")
    return run_response(row), False


def run_assessment(session: Session, service, member_key: str, actor: str,
                   body: AssessmentRequest) -> tuple[dict, bool]:
    """Commit at most one run per actor/request_id. No model call or action."""
    from agents.detection.integration import IntegrationError

    as_of_utc = utc_timestamp(body.as_of_at)
    bundle = load_patient_bundle(session, member_key)
    checksum = bundle_digest(bundle)
    fingerprint = bundle_digest({"manifest_sha256": STAGE_C_MANIFEST,
        "member_key": member_key, "bundle_sha256": checksum, "engine": "langgraph",
        "contract": "detection-integration-v1", **body.model_dump()})
    existing = _existing(session, actor, body.request_id)
    if existing is not None:
        return _replay(existing, fingerprint)

    request = {"interface_version": "detection-integration-v1",
               "patient_id": member_key, "patient_bundle": bundle,
               **body.model_dump(exclude_none=True)}
    try:
        result = service.assess(request)
    except IntegrationError as exc:
        raise AssessmentRejected(exc.code) from None
    a = result["assessment"]
    row = DetectionAssessmentRun(
        run_id=str(uuid4()), manifest_sha256=STAGE_C_MANIFEST, member_key=member_key,
        requested_by=actor, request_id=body.request_id, request_sha256=fingerprint,
        bundle_sha256=checksum, assessment_id=a["assessment_id"], as_of_utc=as_of_utc,
        recorded_at=datetime.now(timezone.utc).isoformat(timespec="microseconds"),
        trigger=body.trigger, trigger_event_id=body.trigger_event_id,
        snapshot_hash=a["snapshot_hash"], rule_version=a["rule_version"],
        response_sha256=bundle_digest(result), response=result)
    envelope = run_response(row)
    session.add(row)
    try:
        session.commit()
    except IntegrityError:
        # Concurrent retry: rely on DB uniqueness, not a query-only check.
        session.rollback()
        winner = _existing(session, actor, body.request_id)
        if winner is None:
            raise
        return _replay(winner, fingerprint)
    return envelope, True


def _patient_runs(member_key: str):
    return select(DetectionAssessmentRun).where(
        DetectionAssessmentRun.manifest_sha256 == STAGE_C_MANIFEST,
        DetectionAssessmentRun.member_key == member_key).order_by(
            DetectionAssessmentRun.as_of_utc.desc(),
            DetectionAssessmentRun.recorded_at.desc(),
            DetectionAssessmentRun.run_id.desc())


def list_runs(session: Session, member_key: str, offset: int, limit: int) -> list[dict]:
    load_patient_bundle(session, member_key)
    return [run_response(row) for row in session.scalars(
        _patient_runs(member_key).offset(offset).limit(limit))]


def latest_run(session: Session, member_key: str) -> dict:
    rows = list_runs(session, member_key, 0, 1)
    if not rows:
        raise KeyError("No assessment recorded")
    return rows[0]


def get_run(session: Session, member_key: str, run_id: str) -> dict:
    load_patient_bundle(session, member_key)
    row = session.get(DetectionAssessmentRun, run_id)
    if row is None or row.member_key != member_key or row.manifest_sha256 != STAGE_C_MANIFEST:
        raise KeyError("Assessment not found")
    return run_response(row)


def list_member_keys(session: Session, offset: int, limit: int) -> list[str]:
    return list(session.scalars(select(DetectionPatientBundle.member_key).where(
        DetectionPatientBundle.manifest_sha256 == STAGE_C_MANIFEST).order_by(
            DetectionPatientBundle.member_key).offset(offset).limit(limit)))
