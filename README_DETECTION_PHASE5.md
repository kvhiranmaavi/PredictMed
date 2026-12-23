# PredictMed Detection Agent — Phase 5: Clinical Review

Research prototype for Stage A synthetic scenarios. Implements draft review flags, not diagnoses, clinical orders, urgent messaging, referral execution, or medication advice. Clinical policy approval is false. Independent validation is required before actual patient use.

## Install

Requires the Phase 1–4 modules and existing Stage A fixture, schema, and policy profiles. No new dependency.

From the root of feature/detection-agent:
```sh
git branch --show-current
git status --short
unzip -l ~/Downloads/PredictMed_Detection_Phase5.zip
unzip -o ~/Downloads/PredictMed_Detection_Phase5.zip -d .
python3 -m unittest discover -s tests/detection -p 'test_*.py' -v
```
Only clinical_review.py, its tests, and this README are included. Check local modifications before overwriting. No existing module, dataset or policy is replaced.

## Runtime interface

```python
from agents.detection.data_loader import PatientDataLoader
from agents.detection.snapshot_builder import SnapshotBuilder
from agents.detection.screening import evaluate_screening, load_screening_policy
from agents.detection.testing_assessment import evaluate_testing, load_testing_policy
from agents.detection.monitoring import evaluate_monitoring, load_monitoring_policy
from agents.detection.clinical_review import evaluate_clinical_review, load_clinical_policy

loader = PatientDataLoader.from_json()
s = SnapshotBuilder(loader).build(loader.patient_ids[0], "2026-12-22T23:59:59+05:30")
profile = "KDIGO_ADA_DRAFT"
screen = evaluate_screening(s, load_screening_policy(profile))
testing = evaluate_testing(s, screen, load_testing_policy(profile))
monitoring = evaluate_monitoring(s, screen, testing, load_monitoring_policy(profile))
review = evaluate_clinical_review(s, screen, testing, monitoring, load_clinical_policy(profile))
print(review)
```

Clinical review consumes prior intermediate outputs and selected visible evidence. It does not read scenario identities, expected results, future event payloads, or audit exclusions.

## Scope implemented

- DET-CKD-003–006: documented disease vs possible evidence vs no evidence in reviewed records vs unknown. Single lab does not establish chronic diagnosis. Claims are not confirmed diagnoses. Calendar-month/90-day chronicity profile, documented chronic damage markers, intervening resolution guard.
- DET-CNF-001–004: reduced GFR/ACR confirmation review, diabetes two of three distinct specimens, separate chronicity review. Confirmation dates are from Phase 4 signed plans, not invented clinical deadlines.
- DET-REV-001–003: meaningful eGFR change, temporally paired hemodynamic therapy decline review (never causality or treatment instruction), ACR doubling, sample/unit checks. Draft comparator selection is earliest compatible prior specimen within twelve calendar months vs latest exact distinct-day specimen. No learned trend or arbitrary interpolation; cannot prove sustained decline from a pair.
- DET-REV-004/005: draft acute creatinine and urine output patterns; date-only ambiguous timing flagged rather than treated as exact. Known acute context and visible accepted preliminary critical flags kept independently of routine testing completion. Urgent_review is only a flag awaiting approved clinical channel.
- DET-REV-006–008: selected referral review considerations (advanced GFR, persistent marked ACR, hematuria plus A3, explicit verified uncertain cause), fixture-specific NICE sustained progression review, transient and conflicting result review. External KFRE report is separate; threshold remains unresolved, never replaced with RSF.

## Decisions and limitations

Draft synthetic local vocabulary only, no live clinical deployment. Historical clinical context is selected from explicit references where present; otherwise a conservative documented latest-context guard is used; source history reconciliation, baseline suitability, out-of-window acute patterns, precise mixed-unit rounding, comparator/episode selection (including medication-initiation windows), other referral indications, exact staging and chronicity adjudication require clinical review before real use. A pattern in the latest recorded pair is not proof of current acute disease. Relative/absolute lab comparisons use Decimal and source units, with supplied research conversion factors; no harmonizer or creatinine reconstruction. Urine output criterion requires a verified timed interval and positive linked weight; not a urine-volume calculation. The latest three samples are the provisional episode for diabetes confirmation, not universally validated.

The known CKD flag is separate from chronicity evidence in this particular available history. Negative evidence is scoped to available records only, and does not authorize no-action or guarantee no disease. Specialty/urgent review flags are not autonomous action instructions. The external threshold is not approved. Broader clinical exceptions, all exact policy boundary approvals and the five schema-limited checkpoints remain unresolved. Real clinical assessment, human notification and governance are outside this phase; final mapping to detection_output.schema.json and T001–T090 end-to-end acceptance still pending. ML eligibility unchanged.

## Test report

1044 total tests passed on the provided Stage A data: 836 prior regression tests and 208 new checks (177 checkpoint integrity tests and 31 focused tests). Coverage includes chronicity boundaries, confirmation duplicates, meaningful decline/doubling strictness, temporal uncertainty, urine output threshold, equivalent units, critical preliminary results, persistent ACR referral boundary, out-of-order corrections and external risk uncertainty. This is software verification, not clinically validated performance. No changes to the user's Mac or remote repository were performed.
