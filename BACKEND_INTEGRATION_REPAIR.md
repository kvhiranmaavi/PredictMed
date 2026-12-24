# PredictMed backend integration repair — public snapshot

**Base:** PredictMed-main.zip, Git archive commit `4b18d3d70a104e96f4bc1e913d757753708e818b`.

This repair concerns the existing backend, frontend, data persistence and research-model integration. It does not implement, modify or integrate the separate Detection Agent. No clinical rules, frozen ML artifacts, ML implementation, cohort assumptions or original expected research results were changed.

## Diagnosed defects

| Defect | Repair |
|---|---|
| Database and JWT configuration read environment variables but did not load backend/.env | Load the exact backend/.env before settings imports; explicit environment variables take precedence. |
| Alembic silently defaulted to a local SQLite file | Require DATABASE_URL for migrations. No SQLite runtime default. |
| API liveness returned healthy even when essential dependencies were missing | Keep /health as liveness; add /api/v1/ready for table presence, database connectivity, synthetic-model readiness and research CSV presence. |
| ML worker executable pointed to Windows Scripts/python.exe | Choose Windows Scripts/python.exe or macOS/Linux bin/python within the separate .venv-ml environment. No unsafe fallback to arbitrary interpreter. |
| Research CSV omission made every connected login fail via /workspace | Return authenticated workspace identity and explicitly unavailable cohort status; null unavailable counts, no fake records. Operational SQL endpoints and model replay remain independent. |
| Historical import script wrote PostgreSQL patient/history tables while API/agent reads used CSV only | Prefer the explicitly imported historical cohort if populated; otherwise use configured research CSVs. Never combine organization enrollment, private research and synthetic fixtures. |
| Assistant eagerly constructed CSV patient service even for general education and persisted run summaries | Open research cohort data only when an authorized patient context is needed. |
| Nurse creation and orchestration audit could violate foreign keys | Flush new UserAccount and OrchestrationRun before dependent inserts, within the existing transactions. |
| No safe bundled admin provisioning command | Add interactive local CLI; no hardcoded password, no public admin registration, no credential committed. |
| Frontend could silently boot local simulation when backend URL wasn't set | Default to backend at 127.0.0.1:8001. Explicit opt-in to fictional local demo. |
| Doctor and nurse frontend ignored existing organization operations APIs | Connect doctor review queue and authorized human assessment; nurse assignments, case detail, follow-up completion/scheduling, and returns. Preserve backend authorization. |

## Start on macOS (Python 3.12 and Node 22.12+)

**Do not overwrite an existing working .env, virtual environment, data directory or database.**
Extract this ZIP as a separate folder or apply its source changes on a new Git branch.
Use PostgreSQL already configured for the project, with an empty development database or
a backed-up existing development database. Avoid applying migrations to production.

### 1. Database configuration

Make sure PostgreSQL is running and the intended database and role exist. From the project root:

```bash
cd backend
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp -n .env.example .env
```

Edit backend/.env to use YOUR actual PostgreSQL user/password and database.
Example format (not usable credentials):

```dotenv
DATABASE_URL=postgresql+psycopg://YOUR_USER:YOUR_PASSWORD@localhost:5432/predictmed
JWT_SECRET=YOUR_STABLE_GENERATED_SECRET
JWT_ACCESS_MINUTES=30
PREDICTMED_INTEGRATION_ENCRYPTION_KEY=
# Optional authorized private research dataset:
# PREDICTMED_DATASET_DIR=/absolute/path/to/PredictMed_Dataset
```

Generate a secret with `python -c 'import secrets; print(secrets.token_urlsafe(48))'`
and paste it into the .env. Never share it. URL-encode special characters in the
database password. The encryption key is required only for external feeds storing
credentials; use a stable base64-encoded 32-byte key. Do not reset an existing key.

```bash
python -m alembic upgrade head
python -m alembic current
python -m scripts.create_admin admin
```

The CLI prompts for a password twice and refuses to overwrite existing accounts.
If an admin already exists, use that account instead. Do not use simulation accounts
or public doctor/analyst registration to create an admin.

### 2. Isolated ML environment

From the root, in a separate terminal:

```bash
cd models/ml-verification-workspace
python3.12 -m venv .venv-ml
source .venv-ml/bin/activate
python -m pip install -r backend_check/requirements.txt
python backend_check/verify.py
```

Keep this environment separate from backend/.venv. The original model uses the
provided pinned scientific stack, not the API's pandas/NumPy versions. The
worker verifies bundle checksums and the saved model metadata before loading artifacts.

### 3. Start FastAPI

From the root:

```bash
cd backend
source .venv/bin/activate
python -m uvicorn app.main:app --host 127.0.0.1 --port 8001
```

Check `http://127.0.0.1:8001/api/v1/health` (process is alive) and
`http://127.0.0.1:8001/api/v1/ready` (DB ready, model ready, research CSV presence).
A missing private research cohort is separate from the database/model readiness.
Swagger: `http://127.0.0.1:8001/docs`.
Use POST /auth/login, copy the access_token into Swagger's Authorize dialog,
then call protected endpoints. A 401 without a bearer token is expected behavior.

### 4. Start connected React frontend

From the root in another terminal, with Node installed:

```bash
cd frontend/PredictMed_Frontend
npm ci
PREDICTMED_API=http://127.0.0.1:8001 npm run dev -- --port 5175 --strictPort
```

Open `http://127.0.0.1:5175/`. Sign in using the backend admin account.
An empty organization database should show actual zero counts—not fake patients.
Under Data Integration Hub upload only a test or authorized file, validate mapping,
then process. Use the admin staff and assignment functions to create a nurse and
review workflow; sign in as that nurse to view assigned members and follow-ups.
Doctor review queue is scoped to clinical-review-required organization members.
The separate Research replay tab scores the B000–B011 fictional fixture IDs.

Local-only demo is intentional now: `unset PREDICTMED_API; npm run dev:local`.
It is not connected to PostgreSQL or FastAPI.

## Research dataset and remaining boundaries

- The original linked research cohort (747 baseline patients, 2,241 history observations expected by legacy tests) was omitted from the public ZIP, as documented in PUBLISHING_NOTICE.md. For the existing research cohort endpoints supply the authentic approved dataset directory. To import its two historical CSVs into the configured development PostgreSQL database run `python scripts/import_clinical_csv.py --execute` from backend; this script refuses to append if any research patients already exist. Organization imports are a separate schema and are never automatically converted into research patients.
- Full coordinated research agent replay additionally requires the original manifest-verified `simulation/replay/patients.csv` and `simulation/nurse_capacity.csv` in that dataset. The ML fixture bundle alone does not include the original capacity file. The old endpoint continues to fail closed if this archive is missing. A regression test exercises the same algorithm using a clearly temporary, independent test-only capacity fixture; it does not fabricate the original archived results.
- AI Transparency requires the original evaluation.json, benchmarking/reports/benchmark_results.json, explainability/top10.csv, reference_run/models/outer_predictions.csv, outcomes/targets.csv, and linked baseline.csv under the paths in backend/app/api/ai_transparency.py. The corresponding private archives are missing. No invented performance metrics or SHAP were inserted.
- Clinical model inference on organization or historical research patients is deliberately unavailable. The supplied model is a frozen synthetic replay software integration, not a clinically validated live model. A separate, agreed cutoff-aware input contract, clinical-event provenance, cohort compatibility review, model owner validation and integration are still required.
- No Detection Agent files were added or modified.
- External data feeds need actual approved HTTPS sources and credentials; no external provider was contacted.
- This is a research prototype, not a production health-data deployment. Public doctor/analyst registration is the original design and should be restricted in any production rollout. Browser workflow validation should be done locally. The environment did not permit the PostgreSQL server's socket creation, so schema compilation is not live PostgreSQL execution.
