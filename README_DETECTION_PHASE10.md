# PredictMed — Phase 10: Detection Agent backend integration interface

This is an importable Python boundary for the backend teammate, not a replacement for their FastAPI/PostgreSQL/SQLAlchemy application. It uses the existing Detection Agent workflow and draft patient/output contracts. It deliberately accepts only synthetic bundles and never dispatches an ML request, creates a test order or performs clinical actions. No database, frontend, old Lab-Gap code, ROUTE records or new simulated data are added.

## 1. Install and verify

From the existing Detection Agent branch, after Phases 1–9:

```sh
git branch --show-current
git status --short
unzip -l ~/Downloads/PredictMed_Detection_Phase10.zip
unzip -o ~/Downloads/PredictMed_Detection_Phase10.zip -d .
python3 -m unittest discover -s tests/detection -p 'test_*.py' -q
```

Use the Phase 8 LangGraph requirements already installed. No new package dependencies. Tests depend on the existing Stage A fixture, manifest, oracle and config, while the integration service itself never reads a fixture manifest or oracle.

## 2. Local demonstration

```sh
python3 run_detection_integration.py --patient SYN-P00003 \
  --as-of 2026-12-22T23:59:59+05:30 --engine langgraph \
  --output results/detection/integration_demo.json
```

Use --engine python if LangGraph is unavailable; there is no automatic fallback. The demo selects one synthetic patient's complete ledger from the existing functional JSON and constructs a request. The service returns the full assessment plus research-only metadata. The demo does not start a network server. --trigger-event accepts an already received/available canonical event ID for a record_changed invocation.

## 3. Backend teammate: integration contract

### Python import

```python
from agents.detection.integration import DetectionService, IntegrationError

# Instantiate once in the backend process. Policy files are server-owned.
service = DetectionService(engine="langgraph")

def run_detection(patient_id, canonical_bundle, assessment_time, request_id):
    request = {
        "interface_version": "detection-integration-v1",
        "request_id": request_id,
        "patient_id": patient_id,
        "as_of_at": assessment_time,  # timezone-aware RFC3339 datetime string
        "trigger": "manual",
        "patient_bundle": canonical_bundle,
    }
    try:
        return service.assess(request)
    except IntegrationError as error:
        return {"error": error.as_dict()}  # example; backend maps to HTTP status
```

The request and response wrapper schemas are provided. The nested patient_bundle and assessment are independently checked against the existing patient_dataset.schema.json and detection_output.schema.json respectively. This two-stage validation avoids duplicated or divergent clinical schemas. Clients cannot enable a mock adapter or alter policy settings in requests. The optional policy_profile must be in the server-configured allowlist; default is the single default draft profile. An allowed profile is not a clinically approved policy. Other profiles can be enabled for synthetic integration experiments explicitly by the backend process.

### Input mapping

The backend owns database schema, ingestion, normalization and identity resolution. Fetch exactly one patient's record ledger under one consistent read, retaining all linked event envelopes and payload versions, including predecessor references and relevant known future care plans. Return exactly the existing canonical bundle containing schema_version, data_origin, contract_status and all 16 tables (empty arrays where appropriate). Do not drop unselected versions prematurely or invent normal values when data is missing. Source IDs, dates, coverage completeness and explicit unknown status must remain intact. This service enforces single-patient scope and validates canonical linkage but does not verify source completeness against actual EHR systems.

| Trigger | Invocation time | Additional input |
| --- | --- | --- |
| manual | Requested current or historical cutoff | None |
| record_changed | New/corrected record is committed and available to agent | trigger_event_id matching that patient's event, visible by cutoff |
| scheduled_reassessment | Backend timer/job reaches a due assessment time | No event ID; retrieve refreshed ledger |

The trigger is correlation metadata, except that record_changed requires a matching visible event. It does not change clinical rules or demonstrate actual scheduler/ingestion implementation. For a changed record, provide a refreshed bundle rather than the event alone. On a scheduled reassessment, read the refreshed bundle and use the actual cutoff. A null next_reassessment_at means the agent supplied no known calendar transition, not that further care is unnecessary.

### Output mapping

```text
response
  interface_version
  request_id                    # correlation, not an idempotency key
  trigger
  engine
  research_only = true
  prediction_dispatch_allowed = false
  assessment                    # existing detection_output.schema.json
    assessment_id
    patient_id
    as_of_at
    policy_profile
    rule_version
    snapshot_hash
    clinical_assessment
    prediction_eligibility
    routes
    human_review_required
    next_reassessment_at
```

Use findings/evidence refs and review routes to present findings on the dashboard. Routes may coexist. Do not treat them as priority ranks or autonomous clinical decisions. Do not infer missing structured test identifiers from opaque finding IDs; this is a known output contract limitation.

### Proposed backend behavior (not implemented by this package)

1. Authorize access to the patient and ingest/commit source records; maintain canonical version history and deduplication.
2. Fetch the complete single-patient bundle and invoke the interface.
3. Store response in a transaction using assessment_id and a canonical payload digest; replays with identical payload should be idempotent. Detect same ID/different content conflicts; do not overwrite silently. A changed request_id alone is not a new assessment.
4. Serialize updates per patient/profile or compare cutoff/version in transaction; late/older assessments must not replace newer current state. Preserve findings that disappear for review instead of auto-closing clinical tasks.
5. Schedule/reconcile next_reassessment_at, if present, using backend-owned jobs. A new record may cause an earlier reassessment.
6. Display results for human review. Never dispatch real ML inference or clinical actions from this prototype.

The Phase 10.1B in-memory AssessmentJournal replaces the Phase 8 SQLite implementation and can be used for local synthetic lifecycle experimentation only. It is intentionally not instantiated by DetectionService. Production persistence, job scheduling, error retry, authentication/authorization, access logging, secure transport, request size limits, rate limits and clinician approval are the backend/integration team's responsibility. Do not expose this module directly on a public URL or submit real PHI.

### Error handling

IntegrationError has stable code and safe message without embedded input record values. Proposed mapping: INVALID_REQUEST / INVALID_BUNDLE / PATIENT_SCOPE_MISMATCH / TRIGGER_NOT_VISIBLE -> 422; PROFILE_NOT_ALLOWED / SYNTHETIC_ONLY -> 403. These are suggestions, not an implemented HTTP API. Unexpected configuration/engine/internal errors should result in a generic backend 500 and operator investigation, not user-facing traces or the request body. Do not retry malformed requests automatically.

## 4. Verification and limits

The tests compare single-patient integration responses to the existing ordinary-mode workflow at all 177 checkpoints; additional tests exercise schema errors, patient scope, refusal of test controls, profile allowlist, visibility, input immutability, deterministic replay, new-result and calendar-trigger reassessment, and Python/LangGraph parity. These establish software integration compatibility, not clinical validation or real-world operational performance. The Phase 9 independent acceptance status remains unchanged (43 exact fixture ML status discrepancies, T033 category difference, contract limitations and unreviewed clinical prose). No ML eligibility approval, model training, clinical rule changes, real EHR integration or population testing occurred.

## 5. Files to share with the backend teammate
- agents/detection/integration.py
- schemas/detection_request.schema.json
- schemas/detection_integration_response.schema.json
- Existing patient_dataset.schema.json, detection_output.schema.json and config already in shared project
- This README, along with the Phase 1–9 modules and dependencies on the feature branch.

Agree on the database-to-canonical mapping, wire the backend route internally and run joint tests before any merge. This package did not access or modify the team's remote GitHub repository.

The initial 200-test integration run caught one error-code mismatch for an input without a timezone (it was rejected, but labeled INVALID_BUNDLE). That was corrected by enforcing a timezone-bearing timestamp in the request schema and classifying timestamp parsing failure as INVALID_REQUEST. See the final full-suite report for regression results. The first run log is retained for transparency.

Final verified result: **1,825/1,825 software tests passed** (1,625 existing plus 200 new integration tests), with LangGraph 1.3.6. The test suite took about 75 seconds in the development environment; graph compilation happens per request in this prototype. The local LangGraph demo also succeeded with prediction dispatch disabled.
