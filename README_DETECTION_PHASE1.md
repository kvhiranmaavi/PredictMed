# PredictMed Detection Agent — Phase 1: Data foundation

Research prototype. Fresh implementation against the Stage A synthetic input contract; not a clinical decision system. No previous Lab-Gap source or ROUTE dataset was used.

## Apply to your existing branch

Run from the PredictMed repository root. Confirm the current branch and inspect local changes first.

```sh
git branch --show-current
git status --short
unzip -l ~/Downloads/PredictMed_Detection_Phase1.zip
unzip -o ~/Downloads/PredictMed_Detection_Phase1.zip -d .
python3 -m pip install -r detection-requirements.txt
python3 -m unittest discover -s tests/detection -p test_foundation.py -v
git status --short
```

Extract only after confirming you are on feature/detection-agent and that the three target files are empty stubs or safe to replace. If a file already contains your work, merge changes instead of overwriting. The archive contains no dataset, no expected outputs, no changes to ML code, and no edits to shared requirements. It assumes the repository structure agreed in the preceding setup. Python 3.10+ and jsonschema with date-time format support are required; the tests use standard-library unittest (no separate pytest dependency). The existing requirements file may still include pytest for later phases.

## Runtime usage

```python
from agents.detection.data_loader import PatientDataLoader
from agents.detection.snapshot_builder import SnapshotBuilder

loader = PatientDataLoader.from_json()
patient_id = loader.patient_ids[0]
snapshot = SnapshotBuilder(loader).build(patient_id, "2026-12-22T23:59:59+05:30")
print(snapshot["patient_id"])
print(snapshot["tables"]["lab_observations"])
print(snapshot["findings"])
```

The runtime reads only the input JSON and patient schema. The scenario manifest is read only by tests. Expected results are not used to make decisions.

## Internal snapshot interface (provisional)

- tables: basic-quality accepted facts visible to the assessment; not a guarantee of clinical validity or model eligibility.
- review_tables: invalid, bounded, non-final and other limited evidence; inspect by reason/status. Never treat it as an exact model input, nor as routine completed testing. Bounded/method-limited results require dedicated downstream rules. A critical preliminary result is retained for review.
- observation_states: basic observation state (accepted/bounded/limited/invalid) for selected events. Events quarantined at temporal/version selection are in review_events instead.
- selected_events / review_events: canonical event envelopes for traceability.
- findings: internal quality issues, not official detection_output.schema.json findings; routing and rule-ID mapping are future work.
- audit: excluded event IDs/reasons for offline testing/debug; MUST NOT be used by decision rules or sent to a model. Unavailable event payloads are never included.
- patient: unversioned demographics as specified by the input contract. Future or undated positive death status is masked; a complete historical demographic/enrollment model is not available. Do not assert a patient is alive based on a masked status.

The loader assumes one payload row per event, unique patient IDs, explicit resource versions, and the local Stage A schema. It rejects broken/cross-patient/cross-resource references rather than repairing data silently. Timestamps require explicit timezones. Date-only effective facts are compared on the patient-local calendar day; the event envelope is the canonical point-in-time source. Known future-effective records go to review, not accepted facts. Test orders can describe an upcoming appointment even if their order event already exists.

The semantic checks use the supplied synthetic code/unit vocabulary only. They do not recalculate eGFR, convert units, establish chronicity, approve monitoring schedules, validate clinical plausibility exhaustively, verify source content cryptographic hashes, enforce clinical workflow or determine ML eligibility. Additional production mapping, reconciled row-level timestamps, exact deduplication across sources, access controls, versioned demographics and clinical validation are needed before real use. Do not infer missing = never tested, or invalid = normal.

## Executed tests

Against the provided full Stage A JSON/schema/manifest: 196 tests passed (177 separate checkpoint integrity checks, 19 focused foundation tests). The focused checks cover schema errors, missing file/patient, duplicate ID, wrong patient/event association, missing event payload, timezone boundaries, immutability, correction selection, future-effective records, delayed results, out-of-order revisions, diagnosis changes, order lifecycle, preliminary and discordant results, invalid data, censored measurements, and repeatability.

This is not clinical T001–T090 acceptance testing. No ML eligibility, screening, monitoring, clinical-review, routing or LangGraph decisions have been implemented. The five schema-limited fixture checkpoints remain limited.

Next: implement screening.py with approved/provisional screening policy, then lab_gap.py using the as-of evidence and coverage, followed by monitoring/clinical review, ML eligibility, routing and workflow. Integrate and compare genuine decisions with independent expected results after the corresponding rules are implemented.
