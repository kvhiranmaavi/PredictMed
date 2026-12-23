"""Process-local synthetic-only assessment journal; no database dependency.

A backend owns durable audit storage and transaction boundaries. This journal
is only a standalone lifecycle simulator, not a clinical task system.
"""
from __future__ import annotations

import json
from copy import deepcopy
from datetime import timezone
from threading import RLock

from .ml_eligibility import canonical_hash
from .routing import validate_detection_output, SCHEMA_PATH
from .snapshot_builder import timestamp


class AssessmentJournal:
    """Keep independent journal state for the lifetime of this instance."""

    def __init__(self, *, output_schema=SCHEMA_PATH):
        self.output_schema = output_schema
        self._lock = RLock()
        self._assessments = {}
        self._current = {}
        self._findings = {}
        self._transitions = {}

    def snapshot(self) -> dict:
        """Return a detached, JSON-serializable audit snapshot for inspection."""
        with self._lock:
            return deepcopy({
                "assessments": list(self._assessments.values()),
                "current": list(self._current.values()),
                "findings": [row for group in self._findings.values()
                             for row in group.values()],
                "transitions": [row for group in self._transitions.values()
                                for row in group],
            })

    def record(self, result: dict) -> dict:
        validate_detection_output(result, self.output_schema)
        pid, profile, aid = (result[k] for k in
                             ("patient_id", "policy_profile", "assessment_id"))
        if not pid.startswith("SYN-"):
            raise ValueError("Local journal is restricted to synthetic fixtures")
        cutoff = timestamp(result["as_of_at"]).astimezone(timezone.utc).isoformat(
            timespec="microseconds")
        payload = json.dumps(result, sort_keys=True, allow_nan=False)
        digest = canonical_hash(result)
        key = (pid, profile)
        transitions = []
        with self._lock:
            previous = self._assessments.get(aid)
            if previous is not None:
                if previous["digest"] != digest:
                    raise ValueError("Assessment ID collision with different payload")
                return {"disposition": "replay",
                        "original_disposition": previous["disposition"],
                        "transitions": []}
            current = self._current.get(key)
            disposition = ("current" if current is None or cutoff > current["cutoff"]
                           else "historical" if cutoff < current["cutoff"]
                           else "same_cutoff_conflict")
            assessment = {"assessment_id": aid, "patient_id": pid, "profile": profile,
                          "cutoff": cutoff, "payload": json.loads(payload),
                          "digest": digest, "disposition": disposition}
            if disposition != "current":
                self._assessments[aid] = assessment
                return {"disposition": disposition, "transitions": []}

            # Stage changes before committing so invalid findings cannot leave
            # a partial assessment or partially update lifecycle state.
            old = self._findings.get(key, {})
            updated = dict(old)
            raw = result["clinical_assessment"]["findings"]
            findings = {f["finding_id"]: f for f in raw}
            if len(findings) != len(raw):
                raise ValueError("Duplicate finding ID")

            def save(fid, state, p, transition):
                updated[fid] = {"patient_id": pid, "profile": profile,
                                "finding_id": fid, "state": state,
                                "payload": p, "assessment_id": aid}
                if transition:
                    transitions.append({"finding_id": fid, "transition": transition})

            for fid, f in sorted(findings.items()):
                p = json.loads(json.dumps(f, sort_keys=True, allow_nan=False))
                prev = old.get(fid)
                transition = ("observed" if prev is None
                              else "reobserved" if prev["state"] != "observed"
                              else "evidence_changed" if json.dumps(p, sort_keys=True) !=
                              json.dumps(prev["payload"], sort_keys=True) else None)
                save(fid, "observed", p, transition)
            inactive = "CARE_INACTIVE" in result["prediction_eligibility"]["reason_codes"]
            for fid in sorted(old.keys() - findings.keys()):
                state, p = old[fid]["state"], old[fid]["payload"]
                target = "handover_review" if inactive else "not_observed_review"
                if state == "observed" or (inactive and state != target):
                    save(fid, target, p, target)

            self._assessments[aid] = assessment
            self._findings[key] = updated
            self._current[key] = {"patient_id": pid, "profile": profile,
                                  "cutoff": cutoff, "assessment_id": aid}
            self._transitions[aid] = [{"assessment_id": aid, **x} for x in transitions]
        return {"disposition": disposition, "transitions": transitions}
