# PredictMed Detection Agent — Phase 6: ML eligibility bridge

Research prototype. No new prediction model is trained or called. Actual ML owner contract remains provisional, and the provided Stage A policy authorizes zero real predictions.

## Install

Requires phases 1–5 and existing Stage A fixture, schema, manifest, test harness and policy configs. No new dependencies. From feature/detection-agent:

```sh
git branch --show-current
git status --short
unzip -l ~/Downloads/PredictMed_Detection_Phase6.zip
unzip -o ~/Downloads/PredictMed_Detection_Phase6.zip -d .
python3 -m unittest discover -s tests/detection -p 'test_*.py' -v
```
Only ml_eligibility.py, tests and README included. Inspect local changes before overwriting.

## Runtime usage

```python
from agents.detection.ml_eligibility import load_ml_policy, evaluate_ml_eligibility

# Pass unchanged results from phases 1–5.
result = evaluate_ml_eligibility(snapshot, screening, monitoring, clinical, load_ml_policy())
print(result["prediction_eligibility"])
```

The nested prediction_eligibility object matches that portion of detection_output.schema.json. Internal evidence includes history, point dates, candidates, reasons, request hash, mock marker and authorization. Do not invoke actual prediction based on status alone: require prediction_authorized. Mock route is solely for tests when mock_prediction_route_allowed is true. Runtime does not access manifest, expected results, or test harness.

- DET-ML-001: active adult with documented CKD, known version-matched target history, stable supported care context. Child, inactive and verified prior endpoint are not eligible; urgent, acute and special care (including G5 pending advanced care compatibility) hold; unknown remains unknown.
- DET-ML-002: accepted exact positive indexed CKD-EPI-2021 values are provisional history candidates, not proof of model compatibility. Count distinct dates, deduplicate same specimen, never average different specimens. Exact 0/6/12 month dates anchored backwards from local assessment date with calendar clipping; provisional anchor to confirm with owner. No interpolation or tolerance, no mock-coarse/censored data. Ambiguous required-date specimens or quality problems require review.
- DET-ML-003: versioned adapter receives copied accepted as-of records and relevant event envelopes, exact point candidates, endpoint version and horizon. Response must echo request hash and function version, status and reason. Missing, failed, stale or malformed responses fail closed. Owner is responsible for baseline and feature compatibility.
- Real policy readiness guard requires approved owner/clinical contract, ordered 37 distinct feature names, complete per-feature handling, endpoint and eligibility versions and explicit zero-day tolerance. These are proposed integration conventions, not actual signoff. Future contract changes require owner verification and secure integration before production. Nonzero tolerance and changed model shape need revised validation.
- Missing UACR, historical creatinine and medication onset are not independent ML blockers; clinical testing gaps remain.
- Test-only EndpointTestEvidence and EligibilityAdapter(mock_only=True) explicitly injected by tests from Test_Harness.json. Never written into patient records. Mock eligible can exercise routing but prediction_authorized remains false. Synthetic mode is not secure production authorization. No simulated risk scores.
- Precedence: inactive/child, safety, confirmed prior endpoint, CKD verification, other prerequisites, history, unknown endpoint, then owner dependency. Independent history insufficiency retained as evidence even if another prerequisite prevents prediction.

## Unresolved owner requirements

Ordered predictors and feature types/handling, baseline payload, real endpoint definition and version, approved anchoring/tolerance and irregular interval policy, harmonization compatibility, actual target-event history and real function/model version, secure owner adapter and clinical approval. No invented requirements based on ROUTE v3 or Stage A. Original ml_policy.json is read unchanged.

## Results

1,247 tests passed: 1,044 regression tests plus 203 new checks (177 checkpoint/schema/fail-closed tests and 26 focused checks). Explicit harness mock tests T077, T079, T081, T082 and T083. Checks include unknown target, irregular/same-day measurements, special-context hold, optional fields, function errors, stale hash and wrong version, evidence isolation, and zero genuine Stage A eligibility. No actual model predictions or complete T001–T090 final-output acceptance; clinical and model validation pending. No changes made to user's Mac or remote branch.
