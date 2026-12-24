# PredictMed — Detection and research orchestration

Status: synthetic, offline research prototype. No clinical approval, live prediction dispatch, public API, or automatic healthcare actions. The original ML pipeline under src/ is unchanged.

## Installation from repository root

Use the existing ML environment on macOS:
```sh
venv/bin/python -m pip install -r detection-requirements.txt -r detection-workflow-requirements.txt
```

The ML dependencies are in requirements.txt. The three trained artifacts are local and must not be committed publicly: models/forest.json, models/report.json, data/layer2/lmm.json. docs/fields.csv is the source feature specification already tracked. If missing, use the owner's original workbook and documented main.py layer1, layer2, train commands. Never train on Stage A/B synthetic cases.

## Run and test Detection

```sh
venv/bin/python -m unittest discover -s tests/detection -p 'test_*.py' -q
venv/bin/python run_detection.py --patient SYN-P00003 --engine langgraph --as-of 2026-12-22T23:59:59+05:30 --output results/detection/Single_Patient.json
venv/bin/python tests/detection/validate_detection_acceptance.py --engine langgraph --output results/detection/Acceptance.json
```

Phase 10.1F software validation: 1857 tests, 90 scenarios, 177 checkpoints, 380 structured assertions and 39 lifecycle checks passed. Stage B local execution: 1000 synthetic patients in 6.783 seconds, no reported processing failures. Does not establish clinical effectiveness. Decision remains NOT_FULLY_ACCEPTED_RESEARCH_PROTOTYPE; clinical signoff, model contract, schema and persistent lifecycle open items remain.

Detection receives a canonical single-patient ledger and cutoff, with 16 schema tables (patients, enrollments, coverage, claims, conditions, risk_facts, assessment_markers, clinical_contexts, lab_observations, medications, test_orders, care_plans, access_factors, events, clinical_observations, ml_contexts). It runs snapshot -> screening -> testing -> monitoring -> clinical review -> eligibility -> routing. It outputs assessment identity, findings with rule and source evidence refs, ML eligibility, routes, review requirement and reassessment time. Input schema: schemas/patient_dataset.schema.json. Output schema: schemas/detection_output.schema.json.

## Backend interface

```python
from agents.detection.integration import DetectionService
service = DetectionService(engine="langgraph")
# canonical_bundle must be precisely one synthetic patient's complete ledger.
response = service.assess({
    "interface_version": "detection-integration-v1",
    "request_id": "local-001",
    "patient_id": "SYN-P00003",
    "as_of_at": "2026-12-22T23:59:59+05:30",
    "trigger": "manual",
    "patient_bundle": canonical_bundle,
})
```

This is Python, not a web endpoint. Request and wrapper response schemas live in schemas/detection_request.schema.json and schemas/detection_integration_response.schema.json. The alternative triggers are record_changed (requires trigger_event_id referencing a visible event) and scheduled_reassessment (fresh ledger). Backend owns authenticated retrieval, normalization, consistent patient scope, all record versions and event links, durable ingestion/deduplication, transaction storage, idempotency, scheduler, access controls and clinician approval. Do not pass actual PHI. Use IntegrationError.code and safe message; do not return raw traces or submitted patient records. Response does not authorize prediction dispatch.

## New central orchestrator — run

```sh
venv/bin/python -m unittest discover -s tests/integration -p 'test_*.py' -v
venv/bin/python run_predictmed.py --patient SYN-P00003 --engine langgraph --as-of 2026-12-22T23:59:59+05:30 --model-root . --output results/detection/PredictMed_Single.json
```

Run Stage B if the materialized synthetic overlay dataset already exists locally:

```sh
venv/bin/python run_predictmed.py --all --engine langgraph --as-of 2026-12-22T23:59:00+05:30 --input data/stage_b/PredictMed_Stage_B_v2_Stage_2.json --model-root . --output results/detection/PredictMed_Stage_B.json
```

--model-root verifies local model artifacts and attaches hashes; it does not activate prediction. Omit this flag to run without artifacts. The orchestrator calls existing DetectionService, preserves its assessment and prediction gate, generates an evidence-based review summary and draft follow-up proposals. The review queue puts explicitly flagged urgent cases first and otherwise sorts by patient ID (not a clinical risk ranking or capacity optimization). All proposals require human review; none are executed or automatically closed. This is deterministic coordination, not an LLM clinical reasoning agent, optimized Priority Agent, approved Follow-up Agent, production API, or durable care management. No independent diagnosis, medical orders, outreach, or treatment.

## ML inference adapter

agents/inference_adapter.py reuses src/features.py and src/layer3/predict.py. It projects slopes using the saved fit (no refitting), reproduces candidate rounding, and applies only training-manifest-supported missing value fills to explicitly normalized baseline inputs. UPCR is not UACR. Missing eGFR, unknown binary comorbidities/medications and unapproved raw unit/coding conversions are never silently accepted. The adapter is for already normalized ROUTE-format inputs and cannot determine live model eligibility.

```sh
venv/bin/python run_model_research.py --model-root . --output results/detection/Research_Model_Demo.json
```

For the private parity check against local Layer 1 records (no label reads or patient-row export):

```sh
PYTHONPATH=. venv/bin/python tests/integration/validate_rebuilt_model.py --output results/detection/Artifact_Validation.json
```

The demonstration uses an independent fictional normalized input, not a Detection patient. Do not present its probability as a patient risk or as a successful integrated clinical dispatch. It is a separate offline software test.

The current DetectionService always emits prediction_dispatch_allowed=false. The canonical bundle-to-baseline mapping, eGFR method compatibility (study reported series versus current draft exact CKD-EPI 2021 check), live endpoint eligibility, known baseline units, and model-owner approval remain unresolved. Do not use UACR as UPCR, substitute unavailable pre-index data or force the eligibility policy to approved. No risk is attached to a blocked patient; prediction status is blocked and risk_12m is null.

## Handoff and results

- Existing Detection code, policy, schemas, model training code, and training data unchanged.
- The supplied model contains 400 trees, 37 exact features, 12-month horizon, 629 training patients/67 events; the 118 holdout inputs were checked privately against the same frozen preparation/scoring code.
- Training feature CSV was reconstructed with an identical hash. All 118 held-out rows had identical engineered features and probabilities. This compares software paths, not clinical performance or external validation. No holdout labels used in this parity audit.
- The new integration test suite verifies feature construction, missingness, artifact validity, engine parity, patient identity, blocked scoring and review proposals.
- Stage A population orchestration: 161/161 synthetic patients processed; 148 proposed review queue entries; zero model dispatches by design.
- Next: owner-approved raw mapping/eligibility, separate clinical reasoning and capacity-aware prioritization, approval persistence, human-supervised follow-up, backend/dashboard and joint tests.

Do not commit generated outputs, original patient workbook, training/holdout data, or the model artifacts to a public repo.
