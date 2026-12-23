# Detection compatibility with revised PredictMed ML

Research prototype only. Install on top of Phase 10.1F + Stage B interface
fix + Linked Replay Adapter. No existing clinical rules, schema, original
37-feature ML gate or ML implementation are overwritten.

## Run the new workflow

From the Detection repository root with its existing venv:

```sh
venv/bin/python -m unittest discover -s tests/integration -p 'test_detection_handoff.py' -q
venv/bin/python run_detection_handoff.py \
  --dataset ~/Downloads/PredictMed-New-ML-Check/PredictMed_Dataset \
  --engine langgraph \
  --output-dir results/detection/Latest_ML_Handoff
```

The output directory must be new. The input is the extracted new dataset
root (contains manifest.json), not the ML project or ZIP.
The runner checks hashes and synthetic identity of 12 selected simulation
files; it does not consume any training data, labels, or test-only oracle.

## Outputs for the orchestrator/backend owner

- detection_handoff.csv: exact supplied runtime template header; one row
  per Detection review route. case_id = assessment ID + route (stable for
  that assessment). member_key is the original S key. as_of is an ISO day.
  gap_type is a Detection route; evidence_refs is a JSON array of canonical
  event IDs; status is review_required, not an authorized order. An empty
  array is possible for absence/unknown-context findings. No inference.
- Detection_Details.json: per-member original schema-validated Detection
  response, raw input anchor checks and original visible source evidence.
  canonical_event_source_refs resolves canonical references into source
  rows. Contains fictional source records; keep out of source control.
- Detection_Handoff_Summary.json: aggregate counts and versioned ML profile.

## Equation and role boundary

The reviewed ML owner source revision is pinned in
config/detection_model_handoff.json. The RSF uses 36 selected features,
JSN2009, 0/6/12 calendar-month input dates, and a 12-month prediction horizon.
This is a description of the reviewed artifacts, not a medical model
endorsement. Clinical Detection still uses its existing draft comparability
and eligibility policy. Its old prediction_eligibility field is explicitly
labeled as legacy in the new envelope. The new model_input_availability
describes presence of raw candidate lab inputs at the required dates only:
- anchor_inputs_present: at least one reported JSN2009 or supported
  IDMS creatinine candidate at each of the three calendar anchors;
- anchor_inputs_missing: at least one anchor has no such candidate;
- context_review_required: a visible AKI/dialysis/transplant event or
  underage at first anchor.

These are not the model's actual eligibility decisions. Layer 1 still must
check conflicts, units, assay, clinical context, sudden drops, eligibility,
baseline and feature completeness. No JSN calculation, equation substitution,
model execution, new clinical threshold, eligibility override, or treatment
decision is made here. The profile is not dynamic discovery of any future
model artifact. Model-owner and backend-owner interface review remains needed.

## Source mapping and limitations

- S workflow keys are separate from B fixed-schedule model replay keys.
  The supplied 120 S cases lack a verified model-compatible baseline contract.
- Day-only availability uses UTC end-of-day (synthetic convention). Records
  not yet collected/available are excluded; later order completion, order
  results and care-plan decisions are masked. Due dates are retained as
  source evidence, not fabricated appointments or clinician plans.
- Lab value and equation labels are preserved. UPCR g/g -> mg/g and urine
  creatinine g/L -> mg/dL are unit conversions only; raw source row retained.
  Non-Detection analytes, unverified pharmacy fills, generic care plans and
  vitals not supported by Detection remain visible source evidence. No
  clinical observation is inferred from insurance claims. Lab order
  result_mg_g is retained when visible but not promoted into a validated lab
  observation because the order feed lacks specimen/result status metadata.
- Diagnoses lack verification/active-state fields. Medication starts/stops
  are recorded without asserting adherence. Historical AKI/dialysis/
  transplant events do not establish recovery/current dialysis status.
- No unrecorded enrollment, negative clinical facts, prior outcome,
  verified CKD diagnosis or approved treatment plan is inferred.
- Duplicate lab IDs are preserved under unique canonical event keys;
  source record IDs remain available for reconciliation.
- All new output is scoped to research; it does not grant clinical permission.

## Separate B model replay

The existing run_linked_replay.py remains unchanged. It can reconcile the
12 independently generated B risk scores; that is not Detection dispatch.
Do not mix the B and S fixture workloads. Production integration, clinical
signoff, and actual model-side eligibility are not demonstrated by these tests.
