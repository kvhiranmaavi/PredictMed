# Research agent replay

`GET /api/v1/agents/research/replay?review_minutes=20` coordinates the existing
deterministic `clinical_reasoning` and `care_prioritization` agents. It requires
an authenticated `admin` or `doctor` bearer token. The worker supplies the
verified model results and cutoff-visible synthetic histories for `B000` through
`B011`; the coordinator joins those results to the manifest-checked synthetic
assignment and nurse-capacity fixtures in `datasets/PredictMed_Dataset`.

The response includes one research summary per fixture and a proposed queue
split into proposed, overflow, and data-review work. `review_minutes` is a
positive whole-number research replay parameter (default 20). The snapshot is
fixed by the synthetic fixture date. Outputs are marked `research_only`,
`synthetic_only`, and `not_clinically_validated`. Every proposed queue entry
requires nurse approval. The route does not read database patient records, write
agent-run rows, change assignments, send notifications, or execute care actions.

## Patient analysis orchestration

`POST /api/v1/agents/patients/{patient_id}/analysis` accepts a JSON object with
an optional `components` array. The array can select `patient_data_analysis`,
`ckd_risk_analysis`, `clinical_information_support`, `care_coordination`, and
`explanation_reporting`; an empty object selects all five. Duplicate or unknown
component names are rejected. The route requires an authenticated `admin` or
`doctor` and obtains the requested record only through the existing
`PatientService`.

Components execute in a canonical order. Each response has a run ID,
per-component `success`, `failed`, or `skipped` status, and validated outputs.
Downstream components are skipped when required upstream output is unavailable.
The explanation report keeps observed fields and source references separate
from generated summaries. It does not invent dates, feature attribution, or
clinical conclusions.

The patient service currently reads the project's research cohort files. The
CKD risk component is therefore explicitly skipped for these records. Verified
synthetic B000-B011 risks remain available only through the existing research
replay route and are never attached to a patient-service record. The run remains
persisted as operational tracking only. Patient IDs, clinical observations,
generated prose, passwords, and tokens are not stored in orchestration records.
Execution summaries contain allowlisted counts and status codes. Proposed care
items remain proposals; no approval or care action is persisted.

### Persistent run records

The analysis route stores an orchestration run, requested component executions,
and audit events using migration `0003_orchestration_tracking`. Records can be
retrieved through `GET /api/v1/agents/runs`, `GET /api/v1/agents/runs/{run_id}`,
`GET /api/v1/agents/runs/{run_id}/executions`, and
`GET /api/v1/agents/runs/{run_id}/audit`. Admins can inspect all runs. Doctors
can inspect only runs they started. Analysts are denied. These endpoints expose
operational metadata and minimized summaries, not patient-level outputs.

Each selected component has a durable `running` record before execution and a
terminal success, failure, or skip record afterward. Persistence errors fail
the request rather than returning an untracked successful result. The migration
adds only orchestration tables and does not alter patient or user schemas.

These agents are deterministic research components, not an LLM, autonomous
planner, or production decision system. Unavailable SHAP or other explanations
remain unavailable; the summary agent does not fabricate them.

The standalone follow-up candidate is not connected to this replay. It requires
an approved follow-up policy and persistent, authenticated event handling. The
backend does not yet have those approved policy inputs or runtime tables. Live
clinical agent operation remains pending the clinical inference data and
provenance requirements described in `ML_RESEARCH.md`.
