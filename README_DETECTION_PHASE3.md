# PredictMed Detection Agent — Phase 3: Testing Assessment

Fresh implementation of test evidence and order-state assessment for the single Detection Agent. No separate Lab-Gap Agent, previous architecture code, or ROUTE v3 rows. Research prototype only; no clinical approval.

## Install
Requires the Phase 1 and Phase 2 files and the already installed Stage A fixture, schema, manifest and policy profiles. No new dependencies.

From the root of your checked-out feature/detection-agent branch:

```sh
git branch --show-current
git status --short
unzip -l ~/Downloads/PredictMed_Detection_Phase3.zip
unzip -o ~/Downloads/PredictMed_Detection_Phase3.zip -d .
python3 -m unittest discover -s tests/detection -p 'test_*.py' -v
```

If agents/detection/lab_gap.py is still an empty, unused scaffold, it can be removed after checking its content and imports. There is no reference to it in this release. Do not delete existing work without examining it. Merge rather than overwrite any edited files.

## Runtime interface
```python
from agents.detection.data_loader import PatientDataLoader
from agents.detection.snapshot_builder import SnapshotBuilder
from agents.detection.screening import load_screening_policy, evaluate_screening
from agents.detection.testing_assessment import load_testing_policy, evaluate_testing

loader=PatientDataLoader.from_json()
s=SnapshotBuilder(loader).build(loader.patient_ids[0], "2026-12-22T23:59:59+05:30")
profile="KDIGO_ADA_DRAFT"
screen=evaluate_screening(s,load_screening_policy(profile))
results=evaluate_testing(s,screen,load_testing_policy(profile))
print(results)
```

Only visible snapshot facts are used; no manifest, expected results, audit, or future observations enter the runtime decisions.

- DET-SCR-005 and DET-GAP-001–004: missing result evidence, pair assessment, coverage and history uncertainty. No invented clinical baseline lookback. Optional baseline_start explicitly restricts the recorded-evidence window. "both_results_recorded" is historical evidence, not a claim that the patient is current, healthy, or requires no review.
- DET-ORD-001–003: matching clinician-authorized orders, appointments, collected/pending, completed without result, cancelled/rejected, and replacements. No order or claim is a measured result. Only accepted result evidence linked to a matching order fulfills it. Avoid duplicate order is a review signal, not authority to postpone needed care. Existing tasks are retained even when routine scope is inappropriate.
- Simple draft annual screening clock and narrow explicit or annual signed-plan timing: supports due-today/approaching/overdue examples. Current_task_unmet is separate from missing historical evidence. Complex plan conflicts, confirmation, post-AKI tasks, matrix-derived schedules and full monitoring are deferred to monitoring.py; due_unknown is intentional when not established. No inferred universal interval or automatic outreach.
- Final reported bounded observations are retained as bounded test evidence, not exact model predictors. Serum creatinine is not a substitute for eGFR; UPCR is not a substitute for UACR. No eGFR calculation.
- Mock UACR derivation and coarse unknown-equation screening evidence only under their corresponding Stage A test profile AND explicit synthetic_test_mode=True. Default is False. Mock ratio calculation is restricted to two accepted same-specimen urine components in mg/dL with matching collection evidence and positive denominator; no conversion or fabricated patient observation. Output retains mock derivation separately; it is not model input. Actual harmonization, derivation governance and clinical validation remain pending.
- Claims/history reconciliation is conservative; attestation only applies to its documented interval. Source completeness is per recorded source, not proof of never tested, and no unsupported external result is synthesized.
- Results are intermediate internal fields, not final detection_output.schema.json, clinical route decisions, or ML eligibility. Further production-grade reconciliation (cross-source order linkage, more complete plan validity, duplicate identifiers, external mappings, claims and precise source coverage windows) is still required. Do not use this to prescribe, order tests, or triage real patients without approved clinical workflow.

## Test report
All 603 tests passed on the provided Stage A dataset: 401 Phase 1+2 regression checks and 202 new testing-assessment checks (177 checkpoint integrity checks plus 25 focused tests). These include missing eGFR/UACR, claims, bounded attestations, external evidence, due-date boundary, order lifecycle, cancellation and replacement, bounded results, mock ratio guards, late/future/preliminary results and repeatability. These are not complete T001–T090 final output acceptance checks and do not establish clinical validity. No changes have been made to the user's Mac or remote branch.
