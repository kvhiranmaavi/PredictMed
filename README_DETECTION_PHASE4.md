# PredictMed Detection Agent — Phase 4: Monitoring

Fresh implementation against the Stage A research contract. Not clinically approved. Requires Phase 1–3 and the existing synthetic input, manifest, schema and configuration. No new dependencies, no ROUTE v3 dependency, no separate agents.

## Install
From the root of feature/detection-agent:
```sh
git branch --show-current
git status --short
unzip -l ~/Downloads/PredictMed_Detection_Phase4.zip
unzip -o ~/Downloads/PredictMed_Detection_Phase4.zip -d .
python3 -m unittest discover -s tests/detection -p 'test_*.py' -v
```
Only monitoring.py, its tests and this README are added/replaced. Inspect existing edits before extracting.

## Runtime interface
```python
from agents.detection.data_loader import PatientDataLoader
from agents.detection.snapshot_builder import SnapshotBuilder
from agents.detection.screening import evaluate_screening, load_screening_policy
from agents.detection.testing_assessment import evaluate_testing, load_testing_policy
from agents.detection.monitoring import evaluate_monitoring, load_monitoring_policy

loader = PatientDataLoader.from_json()
s = SnapshotBuilder(loader).build(loader.patient_ids[0], "2026-12-22T23:59:59+05:30")
profile = "KDIGO_ADA_DRAFT"
screening = evaluate_screening(s, load_screening_policy(profile))
testing = evaluate_testing(s, screening, load_testing_policy(profile))
monitoring = evaluate_monitoring(s, screening, testing, load_monitoring_policy(profile))
print(monitoring)
```
The application selects the profile. Test-only synthetic evidence requires Phase 3's explicit opt-in. No expected output, scenario identity or future records are used by runtime rules.

## Implemented scope
- DET-CKD-001/002: category dimensions using the report's proposed boundaries; original ACR units, no silent conversion, missing ACR remains unknown, comparator bounds classified only when the whole admissible interval belongs to one category. Multiple same-day incompatible categories are unresolved. Latest interpretable observation is not necessarily the latest raw result.
- Stable adult usual-pathway context required for stable categories. Evidence with explicit transient-context references is not used to classify or reset a clinical clock. This is a conservative prototype guard; comprehensive historical context association and clinical review are later work.
- DET-MON-001/002: established-CKD annual minimum and all 18 matrix cells, including literal 4+. Matrix is only a suggestion, not a due-date calculator. Even with explicit plan the matrix may be retained as a reference; plan takes precedence for supported deadlines. Unknown category does not invent a matrix cell. Annual minimum date is not an assurance of adequate advanced-stage follow-up.
- DET-MON-003–005: separate component clocks, calendar months with leap-year clipping, supported signed plan frequencies 1–4/year, explicit dates, active plan validity and superseded plan selection via Phase 1, conservative ambiguity handling, configured approach window. Unknown date stays unknown; no general annual interval for non-diabetic risk alone. Pending orders never satisfy a test or erase an overdue date.
- DET-MON-006: separate post-AKI task from applicable plan, with configurable draft surveillance duration; missing episode/plan information requires review. Separate explicit confirmatory tasks are not treated as routine. Later results flag task-specific completion review rather than inventing recovery or diagnostic confirmation.
- Output is an internal intermediate object, not final detection_output.schema.json, clinical routes or ML eligibility. Use monitoring.routine_tasks as the authoritative intermediate schedule over Phase 3's preliminary draft clock; carry forward Phase 3 testing/order evidence. No diagnoses, clinical urgency conclusions, outreach or treatment actions.

Limitations: synthetic code map, provisional boundaries/config, conservative context behavior, only explicit linked confounders, no validated clinical policy, no production record integration. No exact clinical due date derived from the grid or 4+. Ambiguous and changed plans require reconciliation; there is no automatic clinician override. Acute/special context does not imply no need for care. Chronicity, safety/escalation, trend comparison, referral review, final routing and ML eligibility remain separate. All policies remain draft.

## Test report
836 tests passed: 603 prior regression checks and 233 monitoring checks (177 checkpoint integrity tests, 18 matrix cells, 18 G/A boundary cases, and 20 focused tests). No full T001–T090 end-to-end acceptance or clinical validation claimed. Not run on the user's Mac and no remote branch changes.
