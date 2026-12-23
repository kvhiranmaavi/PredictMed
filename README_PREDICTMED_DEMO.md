# PredictMed combined research demonstration

After installing the Integration Prototype, Stage B Interface Fix and Care Workflow
Prototype, this patch adds a single command that runs two separate lanes.

1. Canonical synthetic dataset → Detection → LangGraph orchestration → review
   queue → capacity planning. Prediction remains blocked.
2. Independent fictional ROUTE-format example → frozen 37-feature preparation
   → trained 400-tree model → 12-month probability → seeded permutation-based
   Shapley attribution estimate. No Detection patient is linked.

No eligibility policy, model training, or original clinical rules are modified.
This does not establish a working Detection-to-ML dispatch pathway.

## Run from the project root

```bash
venv/bin/python -m unittest discover -s tests/integration -p 'test_*.py' -q
venv/bin/python run_predictmed_demo.py \
  --input data/stage_b/PredictMed_Stage_B_v2_Stage_2.json \
  --model-root . \
  --as-of "2026-12-22T23:59:00+05:30" \
  --capacity-minutes 480 --minutes-per-review 15 \
  --output-dir results/detection/demo
```

Expected: 1000 synthetic assessments, 1000 review tasks, zero patient predictions,
32 planned reviews, 968 deferred. The separate fictional example is expected
to produce probability 0.011449353376870008 with the verified model artifact.

Outputs: Detection_Batch.json, Care_Queue.json, Independent_Model_Explanation.json,
Demo_Summary.json. The explanation uses the existing portable probability scorer
for each feature coalition; the reference is the mean score of four explicitly
fictional normalized examples, not a population baseline. Each of 32 seeded
permutations traverses a complete feature replacement path, and contributions
sum to prediction minus reference mean within floating-point tolerance. This is
an approximate interventional Shapley-value calculation, not exact TreeSHAP or
a claim to have used the SHAP library. Additivity is not proof of convergence
or clinical validity. Correlated engineered features can be combined in
unrealistic ways; attribution is not causal. Do not interpret it as clinical advice.

The 480-minute/15-minute capacity is an illustrative administrative assumption.
No actual clinical execution, deployment, authenticated backend, clinician-approved
prioritization or canonical-to-model mapping has been introduced. Model owner
approval and independent clinical validation are still required. Do not commit
private source data, artifacts or generated patient-level results.

### Faster option: reuse the already generated Stage B batch

```bash
venv/bin/python run_predictmed_demo.py \
  --batch results/detection/PredictMed_Stage_B.json \
  --model-root . --capacity-minutes 480 --minutes-per-review 15 \
  --output-dir results/detection/demo
```

The saved batch must pass care-workflow consistency checks and carry the same
model artifact metadata as the currently loaded model. This path was verified
on the complete existing 1,000-assessment Stage B batch; the raw-input mode is
also covered by a synthetic single-patient integration test.
