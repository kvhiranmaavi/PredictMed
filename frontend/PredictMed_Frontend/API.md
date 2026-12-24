# PredictMed API integration

The frontend uses FastAPI by default at http://127.0.0.1:8001. Set
`PREDICTMED_API` before Vite starts to override the backend address. The
fictional local simulation is an explicit opt-in: unset PREDICTMED_API and
run `npm run dev:local`. See [backend integration repair/setup](../../BACKEND_INTEGRATION_REPAIR.md).

## Backend routes

All routes are under `/api/v1`.

| Route | Access | Purpose |
|---|---|---|
| `POST /auth/login` | Public | `{ "username": "…", "password": "…" }` → bearer token |
| `GET /auth/me` | Bearer token | Verifies the token and returns username and role |
| `GET /workspace` | Bearer token | Read-only workspace projection, filtered by backend role |
| `GET /patients` | Admin or doctor | Existing patient list endpoint |
| `GET /patients/search` | Admin or doctor | Search existing patient records |
| `GET /patients/{member_key}` | Admin or doctor | Existing patient detail endpoint |
| `GET /patients/{member_key}/history` | Admin or doctor | Existing history endpoint |
| `POST /predictions/research` | Admin or doctor | Research score for synthetic fixture B000–B011 only |
| `POST /agents/patients/{patient_id}/analysis` | Admin or doctor | Runs selected patient research-analysis components and returns their actual execution results |
| `GET /agents/runs` | Admin or doctor | Admin sees all runs; doctors see only their own |
| `GET /agents/runs/{run_id}` | Admin or run owner | Persisted run metadata |
| `GET /agents/runs/{run_id}/executions` | Admin or run owner | Minimized component execution summaries |
| `GET /agents/runs/{run_id}/audit` | Admin or run owner | Audit events for the run |
| `POST /assistant/chat` | Bearer token; Admin/Doctor context restrictions | Grounded education, backend-loaded patient summaries, or authorized run information |
| `POST /admin/imports/upload` and `/admin/imports/{job_id}/...` | Admin | Persist CSV/XLSX/ZIP uploads, column mapping, validation, processing, errors and history |
| `GET /admin/dashboard` | Admin | Persisted organization member, assessment, assignment, follow-up and import counts |
| `/admin/members`, `/admin/members/{id}/assessment` | Admin; scoped Doctor for clinical-review cases | Organization member directory, workflow status, history, filters and exports |
| `/admin/staff`, `/admin/nurse-capacity`, `/admin/assignments`, `/admin/follow-ups` | Admin; scoped Nurse operations where supported | Staff accounts, capacity, assignments and follow-up workflows |
| `/admin/analytics` | Admin | Persisted review count and editable assumptions for labelled cost estimates |
| `/admin/audit`, `/admin/audit.csv` | Admin | Searchable organization audit events and export |
| `/admin/data-sources` | Admin | HTTPS JSON source setup, connection test, manual sync, schedules and execution history |
| `GET /admin/ai-transparency` | Admin | Verified internal evaluation, benchmark, SHAP and subgroup results |

The frontend keeps the JWT in React memory, sends it as `Authorization: Bearer …`,
and clears it on sign-out or a 401 response. It does not write the token to browser
storage. The API has no logout/revocation route; frontend sign-out clears its
local token and state.

## Workspace data and roles

`GET /workspace` returns `mode`, `user`, aggregate `coverage`,
`individual_records_available`, `members`, and legacy workflow capability metadata.

- Admin and doctor receive existing baseline attributes and history rows. History
  retains nominal `visit_month`, `egfr`, and `equation_evidence`; no dates are
  inferred. `risk_12m` is null and the status says “No eligible clinical
  prediction available.”
- Analyst receives aggregate baseline/history counts and an empty `members` list.
- No role receives invented names, assignments, capacity or workflow states through the research workspace. Authorized orchestration audit
  records are available only through the run APIs.
- Connected navigation supports admin, doctor and nurse. Analyst remains an aggregate-only API role; supervisor is local-demo only. Organization care is separate from this research projection.

## Research demonstration

`POST /predictions/research` accepts only:

```json
{"member_key":"B000"}
```

The frontend offers only fixture IDs B000 through B011. Results are explicitly
labelled synthetic, research-only, and not clinically validated. They are shown
in a separate demonstration area and are never associated with database patients.
This endpoint does not accept clinical values or arbitrary member keys.

Live clinical inference still needs dated cutoff-aware observations, provenance,
clinical event history, and an independent cohort-compatibility review. Research
predictions do not imply clinical validation or a care recommendation.

## Persistent agent orchestration

The connected Admin and Doctor workspaces include an Agent orchestration page.
It uses a patient identifier returned by the authenticated `/workspace` response
and submits selected components to `POST /agents/patients/{patient_id}/analysis`.
Analysts do not receive individual records, do not see the control, and the
frontend will not send an individual-patient request for that role. Backend
authorization remains authoritative.

The page shows component statuses and durations returned by the backend, plus
structured outputs and safe reason codes. During a request it shows only a
waiting state; component progress is not fabricated. CKD output is explicitly
separated as research-only and any numeric CKD output is suppressed in patient
analysis. The explanation report keeps research model text separate from
observations.

Run history is loaded from the persistent run endpoints. Opening a run fetches
its run record, component execution summaries, and audit events. Persisted
execution output is minimized by the backend and does not reproduce full
patient-level component results. Connected-mode API failures are shown as
errors and never replaced by local simulated results.

The Virtual Agent uses the existing React widget and passes only a selected
patient or run identifier with the in-memory bearer token. FastAPI loads the
context through `PatientService` or `OrchestrationPersistence` and applies role
checks. Analysts can use general education only. A Doctor or Admin may explicitly
request “Run the five-component research analysis” after selecting a patient;
the existing orchestrator persists the run and component records. Patient
observations, persisted run summaries, and general education are labelled by
scope. The service is deterministic and does not call an LLM or external API.

## Unsupported workflows

The Administrator data workflows use separate `organization_members` and
`organization_clinical_records` tables; they never import the `R00001` research
cohort as insurance enrollment. Import processing records source/file
provenance and does not call the CKD model. Assessment statuses are persisted
administrative workflow states and do not represent model-generated risk.

External integration currently supports generic HTTPS JSON feeds that return a
JSON array or an object containing `records`. A source must pass a connection
test before sync or scheduling. If a bearer token is stored, configure a stable
32-byte base64 `PREDICTMED_INTEGRATION_ENCRYPTION_KEY` in the backend secret
store; changing that key makes stored credentials unreadable. No external
provider credentials are included. The scheduler runs in-process and polls
persistent schedules every 30 seconds; production deployments should run one
API worker for this scheduler until a dedicated distributed job runner is
configured.

Staff, assignment, assessment, analytics and audit actions are persisted and
role-checked by FastAPI. The nurse and doctor views retain their existing
scoping; importing records does not enable live clinical prediction. Clinical
eligibility remains deliberately uncalculated because the current imported
record contract does not satisfy cutoff-aware clinical inference requirements.

## Local commands

Follow the PostgreSQL/macOS setup in [BACKEND_INTEGRATION_REPAIR.md](../../BACKEND_INTEGRATION_REPAIR.md).
The API requires backend/.venv, and the research worker requires the independent
models/ml-verification-workspace/.venv-ml environment. PostgreSQL is explicit;
migrations do not silently write to a local SQLite file. `GET /api/v1/ready`
reports connection/schema readiness, research model state and CSV availability.

Production builds must use a reverse proxy for /api and an appropriately
secured deployment. Never expose the fictional Vite demo to a network.
