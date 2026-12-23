# PredictMed · Three-layer research project

Use the unchanged **PredictMed_Dataset_Linked.zip**. This checkout contains the Python implementation and tests. The fitted reference run is distributed separately. The dataset stays separate. Do not upload the project, trained models or outputs to public repositories.

## Start on Windows

1. Open the directory containing main.py in VS Code.
2. Copy PredictMed_Dataset_Linked.zip beside main.py. If you extracted it already, place the PredictMed_Dataset directory containing manifest.json there instead. Keep only one copy next to the project. An explicit --data path takes precedence.
3. Use 64-bit Python 3.12 and the VS Code PowerShell terminal. setup.cmd creates a local environment and installs pinned dependencies. Internet access is needed for installation.

The full regression suite and replay require the matching private reference_run/ folder and corrections/original.npz. Obtain these separately from the project owner. For the commands below extract the linked dataset to PredictMed_Dataset beside main.py.

```powershell
.\setup.cmd
$env:PREDICTMED_DATA = (Resolve-Path .\PredictMed_Dataset).Path
.\test.cmd
.\run.cmd replay --out reference_run
```

The replay command requires the private fitted model. Look in reference_run/replay_predictions.csv for 12 fictional patients. Scores are research outputs. Never load joblib files from untrusted sources.

## Train from scratch

```powershell
.\run.cmd all
.\.venv\Scripts\python.exe verify_run.py runs/research
```

This runs the entire pipeline including the full search, saves the models and replays the synthetic cases. A second training run requires a fresh directory, e.g. .\run.cmd all --out runs/second. A failed or interrupted training directory is preserved. Use another directory to restart. Use --jobs 1 on a low-memory computer. Expect many forest fits. For a short execution test only, use .\run.cmd smoke --out runs/quick. Never present smoke model outputs as results.

If your dataset is elsewhere, use .\run.cmd all --data "C:\path\PredictMed_Dataset_Linked.zip". For tests set $env:PREDICTMED_DATA to the same file path.

On Linux or macOS use Python 3.12 in a virtual environment, python -m pip install -r requirements.txt, python -m unittest discover -s tests -v, python main.py all and python verify_run.py runs/research.

## Commands

| Command after main.py | What runs |
|---|---|
| audit | Verify the package, workbook, eligible cohort, history and endpoints |
| demo | Audit, clinical trend fit and synthetic workflow processing without a survival forest |
| smoke | Reduced two-by-two CV, tiny forests and full simulation |
| train | Full nested training and export only |
| replay --out reference_run | Reuse the packaged model and run simulated workflows |
| all | Full training followed by simulation and replay |

The project checks hashes in the dataset manifest. Follow-up equation evidence is limited. See METHODS.md for assumptions. The code does not overwrite an existing models folder when fitting. Audit and simulation reports in an existing output directory can be refreshed.

## Read the outputs

- source_audit.json and eligibility.csv describe source reconciliation and exclusions.
- clinical_timeline.csv contains the real scheduled observations. Chronicity is recorded as of the landmark.
- models/training_report.json, hyperparameters.json and selected_features.json record the fitted model. Search.csv contains internal selection losses. No fixed accuracy target or classification cutoff is used.
- models/outer_predictions.csv holds one out-of-fold score per clinical member. Keep it separate from fitted predictions when evaluating.
- models/individual_trends.csv, lmm.json, candidate_features.csv, spearman_abs.csv and feature_schema.json describe the final refit. These files must never be used as pre-fitted inputs to a new validation fold.
- workflow_timeline.csv, workflow_readiness.csv, measurement_audit.csv and workflow_trends.csv are the fictional laboratory outputs. The audit includes excluded records for traceability, never use it as model input.
- medication_episodes.csv and piecewise_demo.json contain simulated medication patterns, uncertainty and warnings.
- replay_predictions.csv contains the separate 12 linked fictional cases. The supplied care_events table is downstream of prediction.
- See INFERENCE.md for the standalone batch command.

The reference_run folder is private research material. It contains model artifacts and member-level derived data. Agents, backend, dashboard and formal evaluation/benchmarking are separate later work. No medical decisions are authorized.

## Research agents

Clinical reasoning, care prioritization and follow-up live in predictmed_agents.
All outputs require human review. The demo directory contains synthetic unit
fixtures only. Run the agent tests from the repository root with

    python -m unittest test_predictmed_agents test_followup

For a full synthetic replay, supply the linked simulation directory and an unused
output directory. The runner expects trusted local frozen artifacts under
reference_run/models. These artifacts and the linked dataset are excluded from Git.

    python followup_replay.py PATH_TO_SIMULATION runs/followup_new

The replay uses a synthetic SHAP background and fixture-only timing settings.
It treats date-only records as UTC midnight and holds modified requests without
explicit revised approval. It performs no external actions. See the
[backend contract](BACKEND_FOLLOWUP.md) for authentication and persistence duties.
Synthetic checks do not establish clinical validity.
