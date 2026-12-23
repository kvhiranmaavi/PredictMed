# PredictMed — Phase 2: risk-based screening
Research prototype; draft policies, not clinically approved. Requires the Phase 1 files and existing Stage A input/schema/manifest/Policy_Profiles.json.

## Install

From the local repo on feature/detection-agent:

```sh
git branch --show-current
git status --short
unzip -l ~/Downloads/PredictMed_Detection_Phase2.zip
unzip -o ~/Downloads/PredictMed_Detection_Phase2.zip -d .
python3 -m unittest discover -s tests/detection -p 'test_*.py' -v
```

Inspect your working tree first. Only replace screening.py if it is still the previous empty stub; otherwise merge. No data or existing Phase 1 code is replaced. No new dependencies.

## Interface

```python
from agents.detection.data_loader import PatientDataLoader
from agents.detection.snapshot_builder import SnapshotBuilder
from agents.detection.screening import load_screening_policy, evaluate_screening

loader=PatientDataLoader.from_json()
snapshot=SnapshotBuilder(loader).build(loader.patient_ids[0], "2026-12-22T23:59:59+05:30")
policy=load_screening_policy("KDIGO_ADA_DRAFT")
result=evaluate_screening(snapshot,policy)
print(result)
```

Use the configured policy profile selected explicitly by the application. Test profile choices come from the manifest only in the test harness. No clinical authorization is inferred from policy name or fixture settings. The existing policy profile file is read, never rewritten.

## Scope

- DET-SCR-001: known confirmed active targeted risk conditions, documented AKI history, reviewed family/exposure facts and documented persistent hematuria. Synthetic mapping only.
- DET-SCR-002: type 2 diabetes indication and draft annual pair interval.
- DET-SCR-003: Type 1 diabetes calendar anniversary; partial date ranges yield unknown where the boundary is uncertain. Month-end clipping, NICE earlier baseline pathway. NICE earlier baseline alone does not imply a new annual cadence.
- DET-SCR-004: NICE draft long-term medication GFR indication, reported-taking evidence plus chronic_use. Prescriptions/dispensing without reported-taking evidence are flagged for clarification rather than assumed adherence. The only medication represented by Stage A for this rule is lithium.
- Basic age and special-context markers for downstream review. Not a complete DET-CTX implementation.
- DET-SCR-005, DET-GAP-* and MON-* are not implemented in this phase. The next module checks actual test availability/coverage and orders. Screening emits no missing/overdue decisions and no clinical alerts, prescriptions, referrals or model calls.

Internal outputs: risk_indication (indicated/unknown/not_indicated_in_record), indicated_tests, routine_interval_months (draft recurrence, not due dates), risk reasons, evidence event IDs, review reasons, adult_status, documented_active_ckd, pathway, ordinary_screening_scope. These are intermediate facts, not a final detection_output.schema.json response. Known CKD routes to monitoring assessment separately even without any qualifying screening risk. Indicated tests reflect independent risk evidence; they are never instructions to automatically order a test. Do not use ordinary_screening_scope as permission for outreach. A positive risk indication can coexist with incomplete history/alternative context. No-action decisions require later modules.

Limitations: current synthetic code map only; no real ICD/SNOMED/RxNorm mapping. Confirmed status and canonical as-of envelope are the primary inputs for diagnosis/risk facts; broader cross-source contradiction and onset/abatement reconciliation, clinical exposure verification, plan overrides, enrollment reconciliation, abnormal laboratory-driven evaluation and actual clinical policy approvals are deferred. No blanket annual non-diabetic follow-up or age/BMI-only automatic screening. Negative status is scoped to available reviewed risk and covered diagnosis records, not a guarantee of low CKD risk. No ROUTE v3 dependency.

## Test results

401 total tests passed in the development environment: 196 Phase 1 regression tests plus 205 Phase 2 checks (177 per-checkpoint integrity checks, 11 independent T004 risk variants, 17 other screening-focused tests). Test expectations are independent assertions for screening only, not full T001–T090 expected-output/route matching. No test establishes clinical effectiveness.
