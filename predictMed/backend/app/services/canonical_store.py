"""Phase 1: lossless, read-only-once-imported Stage C research ledger.

No oracle, clinical data, or model outputs are loaded. No implicit join to the
legacy patients table. Use the existing validated Detection package on PYTHONPATH.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import DetectionImport, DetectionPatientBundle

STAGE_C_MANIFEST = "1c57f9d22c9c6dd046e8b095e51a783a6bec753b9a6d53fed9a14cb5065fa6e6"
CANONICAL_PATH = "canonical/Stage_C_Canonical.json"
SYN_ID = re.compile(r"SYN-C-[0-9]{4}")


class CanonicalStoreError(ValueError):
    pass


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def bundle_digest(bundle: dict) -> str:
    return digest(json.dumps(bundle, ensure_ascii=False, sort_keys=True,
                             separators=(",", ":"), allow_nan=False).encode("utf-8"))


def read_stage_c(dataset: Path) -> tuple[str, str, dict]:
    """Only this reviewed synthetic fixture is accepted by Phase 1."""
    manifest_raw = (dataset / "manifest.json").read_bytes()
    manifest_hash = digest(manifest_raw)
    if manifest_hash != STAGE_C_MANIFEST:
        raise CanonicalStoreError("Stage C manifest is not the pinned research fixture")
    manifest = json.loads(manifest_raw)
    canonical_raw = (dataset / CANONICAL_PATH).read_bytes()
    canonical_hash = digest(canonical_raw)
    if canonical_hash != manifest[CANONICAL_PATH]:
        raise CanonicalStoreError("Canonical data do not match the manifest")
    data = json.loads(canonical_raw)
    if data.get("data_origin") != "synthetic":
        raise CanonicalStoreError("Synthetic data only")
    return manifest_hash, canonical_hash, data


def import_stage_c(session: Session, dataset: Path) -> dict:
    """Call in a fresh session; the complete import is committed atomically."""
    from agents.detection.data_loader import PatientDataLoader

    mid, cid, data = read_stage_c(Path(dataset))
    loader = PatientDataLoader(data)
    if (len(loader.patient_ids) != 100 or loader.event_count != 2190
            or not all(SYN_ID.fullmatch(pid) for pid in loader.patient_ids)):
        raise CanonicalStoreError("Unexpected Stage C patient cohort or events")
    # Build each patient in source row order, not from inferred baseline fields.
    header = {key: value for key, value in data.items() if key != "tables"}
    bundles = {}
    for pid in loader.patient_ids:
        bundle = {**header, "tables": {
            table: [row for row in rows if row["patient_id"] == pid]
            for table, rows in data["tables"].items()
        }}
        bundles[pid] = (bundle, bundle_digest(bundle))
    with session.begin():
        existing = session.get(DetectionImport, mid)
        if existing is not None:
            current = session.scalars(select(DetectionPatientBundle).where(
                DetectionPatientBundle.manifest_sha256 == mid)).all()
            if (existing.canonical_sha256 != cid
                or existing.schema_version != data["schema_version"]
                or existing.patient_count != len(bundles)
                or existing.event_count != loader.event_count
                or {r.member_key for r in current} != set(bundles)
                or any(r.bundle_sha256 != bundles[r.member_key][1]
                       or bundle_digest(r.bundle) != r.bundle_sha256 for r in current)):
                raise CanonicalStoreError("Existing import is inconsistent; not overwritten")
            status = "already_imported"
        else:
            session.add(DetectionImport(manifest_sha256=mid, canonical_sha256=cid,
                           schema_version=data["schema_version"], patient_count=len(bundles),
                           event_count=loader.event_count))
            session.flush()
            for pid, (bundle, checksum) in bundles.items():
                session.add(DetectionPatientBundle(manifest_sha256=mid, member_key=pid,
                            bundle_sha256=checksum, bundle=bundle))
            status = "imported"
    return {"status": status, "manifest_sha256": mid, "canonical_sha256": cid,
            "patients": len(bundles), "events": loader.event_count,
            "research_only": True, "clinical_dispatch_authorized": False}


def load_patient_bundle(session: Session, member_key: str,
                        manifest_sha256: str = STAGE_C_MANIFEST) -> dict:
    """Retrieve a detached, hash-verified complete ledger for a single patient."""
    if manifest_sha256 != STAGE_C_MANIFEST or not isinstance(member_key, str) or not SYN_ID.fullmatch(member_key):
        raise CanonicalStoreError("Unknown research import or patient scope")
    row = session.get(DetectionPatientBundle, (manifest_sha256, member_key))
    parent = session.get(DetectionImport, manifest_sha256)
    if row is None or parent is None:
        raise KeyError("Patient bundle not found")
    if bundle_digest(row.bundle) != row.bundle_sha256:
        raise CanonicalStoreError("Stored patient bundle integrity check failed")
    bundle = copy.deepcopy(row.bundle)
    if (bundle.get("data_origin") != "synthetic"
        or bundle.get("schema_version") != parent.schema_version
        or len(bundle["tables"]["patients"]) != 1
        or any(r["patient_id"] != member_key for rows in bundle["tables"].values() for r in rows)):
        raise CanonicalStoreError("Stored patient scope or origin is invalid")
    return bundle


def assess_imported_patient(session: Session, service, *, member_key: str,
                            as_of_at: str, request_id: str, trigger="manual",
                            trigger_event_id=None) -> dict:
    """Server-side adapter only. DetectionService validates cutoff and trigger."""
    request = {"interface_version": "detection-integration-v1",
               "request_id": request_id, "patient_id": member_key,
               "as_of_at": as_of_at, "trigger": trigger,
               "patient_bundle": load_patient_bundle(session, member_key)}
    if trigger_event_id is not None:
        request["trigger_event_id"] = trigger_event_id
    return service.assess(request)
