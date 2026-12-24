# Stage C joint research dispatch (synthetic-only prototype)

Install on feature/predictmed-integration after the automatic research dispatch
patch. Requires the released PredictMed_Stage_C dataset (100 fictional members)
and the previously verified ML source/artifacts. The B000–B011 gate, Detection
clinical rules and all previous datasets are unchanged.

## Run on Mac

```sh
venv/bin/python -m unittest discover -s tests/integration -p 'test_stage_c_dispatch.py' -q

ML_ROOT="$HOME/Downloads/PredictMed-New-ML-Check/PredictMed-dev"
venv/bin/python run_stage_c_dispatch.py \
  --dataset data/PredictMed_Stage_C \
  --ml-root "$ML_ROOT" \
  --ml-python "$ML_ROOT/.venv/bin/python" \
  --models "$ML_ROOT/reference_run/models" \
  --engine langgraph \
  --output-dir results/detection/Stage_C_Joint_Integration \
  --confirm-synthetic-research
```

The output directory must be new. No reference score argument exists because
Stage C has no independently generated predictions yet.

## Selection contract

The release manifest, exact six runtime dataset files, canonical schema,
reviewed ML source, exact model artifacts and profile are verified. Only
fictional SYN-C-0001–0100 are admitted. Neither the authored scenarios nor
expected-results and replay test files are read by the runtime workflow.
The original month-zero baseline and cutoff are fixed; no arbitrary feature
mapping or imputation is added. All model inputs are filtered by collection and
availability by cutoff before Layer 1 or scoring. The pinned model-owner
Layer 1 and baseline check run in its separate interpreter with actual
clinical-events input. Each patient is assessed at the original landmark.

A synthetic research selection requires schedule_ready and baseline_check
passed, documented CKD fixture fact, nonacute context, explicit relevant
fixture context with no AKI/dialysis/transplant/pregnancy/urgent flag, no open
test order or post-baseline medication start/stop/change, explicit prior
endpoint fixture assertion false, no unreviewed Detection data-quality or
acute review findings, and the legacy eligibility unresolved reasons confined
to equation compatibility and unapproved target contract. Nonacute chronic
clinical review findings such as advanced-GFR referral are retained and may
coexist with **offline software research selection only**; no actual care
eligibility, action or clinical risk assessment is authorized. No new clinical
threshold, equation conversion or ordinary eligibility override is introduced.
This is a new provisional fixture contract based on the authored dataset,
not an approved clinical model contract.

Only selected members go to the owner's frozen predict.py CLI with --synthetic.
The model can still withhold any score. The output has a null/blank risk for
every withheld case. There is no default score, no clinical dispatch, no
notification/order execution and no prioritization for lending.

Expected on pinned release (not verified by actual ML execution here): 100
assessments, 57 Layer 1 schedule-ready, 40 research-selected, 60 withheld
before model, up to 40 research scores, one model CLI invocation. Five
patients have 15 late laboratory events (three per patient); future records
are excluded from initial assessment and model inputs. They are reassessed
on new event availability via record_changed; no model re-invocation at
the shifted landmark because the original baseline is not mapped to that
new landmark.

## Backend-oriented outputs

- Detection_Assessments.json: validated response per member with Layer 1,
  provisional decision and research model output.
- Eligibility_Decisions.csv: one row/member, assessment ID, time, clinical
  legacy status, Layer 1 status, baseline and selection decision/reasons.
- Predictions.csv: one row/member; research risk blank if withheld.
- Review_Queue.csv: existing handoff schema, review routes with evidence IDs;
  clinical review stays in the queue even for selected research cases.
- Reassessment_Log.json: five later assessments linked to initial assessment
  and visible event IDs; no rescore or clinical dispatch.
- Layer1_Preflight.csv and model_research_scores.csv: actual stage outputs.
- Integration_Summary.json: aggregate results and pinned artifact identities.

Do not commit these outputs or patient data; actual backend integration still
requires the teammate's code and approved API/ORM mapping. There is no
database migration or dashboard in this patch. No model-owner or clinical
approval is implied.

## Validation evidence

Nine standalone gate tests pass. Real Stage C Detection gate with hypothetical
ready Layer 1 selects 40, holds 60. Actual ML invocation could not start
locally because pandera is missing; no successful outputs were published.
A separate mocked transport smoke test (not model results) verifies the full
orchestration shape, source scoping and delayed-event processing. Real model
execution must be verified on the Mac. Do not present mocked scores or
authored expectations as actual ML evaluation.
