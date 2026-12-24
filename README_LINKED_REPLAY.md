# Linked replay compatibility check (new ML model)

This additive patch keeps the existing Detection Agent unchanged. It supports only
the supplied **12 fictional B000–B011 replay cases**, not the 120 separate S
workflow cases or the clinical ROUTE cohort. It checks the patient, lab and
baseline CSV hashes against the supplied dataset manifest and converts the
patient and lab records into the existing 16-table canonical schema. The baseline
table remains model-side, not invented clinical assertions.

From the original PredictMed project root (with the Detection integration
patches installed), run:

```bash
venv/bin/python -m unittest discover -s tests/integration -p 'test_linked_replay.py' -q
venv/bin/python run_linked_replay.py \
  --dataset ~/Downloads/PredictMed-New-ML-Check/PredictMed_Dataset \
  --scores ~/Downloads/PredictMed-New-ML-Check/PredictMed-dev/runs/replay_check/research_scores.csv \
  --engine langgraph \
  --output-dir results/detection/Linked_Replay
```

Use a fresh output directory for a rerun. The optional scores argument reads
the output of the independently run new model, not a scoring request issued by
Detection. The adapter checks synthetic flags, identity, dates and score/status
consistency, not cryptographic authenticity of the score CSV. The supplied
model metadata was separately checked against the dataset manifest and model/
preprocessor file hashes. The seven-file archive has 36 selected predictors,
49 candidates, 200 trees, 747 final training records, and 78 events. Full
model replay was executed on the user's Mac, not this workspace.

Outputs:
- Canonical_Replay.json (12 patients, original source eGFR equation retained)
- Replay_Comparison.json (same synthetic identity, separate assessment and replay)
- Replay_Summary.json (aggregate counts)

The source's day-resolution timestamps are mapped to UTC end-of-day to preserve
day-level availability; UTC is an explicit fixture convention, not an assertion
of clinical location or actual receipt time. The new model treats absent result
status as final in synthetic replay; this adapter uses that fixture convention.
No specimen IDs, disease diagnoses, care enrollment, previous progression
status, negative events, or CKD-EPI values are fabricated. Source result
code/units and JSN2009 equation are retained. Baseline medication/diagnosis
indicators are not interpreted as clinician-verified source evidence.

All 12 cases are unresolved under the ordinary Detection contract and none
authorize dispatch. The user's pasted 12 independent synthetic probabilities
were represented in a temporary CSV for the reconciliation check; these are not
independently reproduced model predictions in this workspace. The report is
a compatibility checkpoint, not end-to-end dispatch, clinical validation,
or authorization. The revised model-specific readiness contract and actual
conditional dispatch remain pending. Do not use actual patient records.
