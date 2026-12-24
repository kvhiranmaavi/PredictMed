# PredictMed Detection and ML Backend Integration

## Implemented

- FastAPI, SQLAlchemy and Alembic integration.
- Canonical patient data storage and Detection Agent adapter.
- Authenticated assessment and review APIs.
- Assessment history and duplicate-request protection.
- Database-backed model input storage.
- Synthetic research prediction dispatch and persistence.
- Prediction retrieval APIs.

## Database migrations

0001: Existing patient tables
0002: Existing user accounts
0003: Canonical Detection import and patient bundles
0004: Detection assessment history
0005: Model runtime inputs and research prediction storage

Coordinate future migrations with the backend owner.
Do not modify previously applied migrations.

## Architecture

Database -> Detection Agent -> Layer 1 eligibility ->
Research ML inference -> Prediction and review storage -> FastAPI

The current research implementation accepts only the pinned synthetic
Stage C fixture. Clinical dispatch is disabled.

The canonical event ledger preserves all sixteen logical data
categories in versioned JSON bundles. Exact model runtime files
are stored separately for reproducible research inference.
General real-time ingestion and normalized production schemas
remain future work.

## Model compatibility

The current inference pipeline uses the teammate's JSN2009
36-feature RSF model and pinned artifacts.

The agents/legacy_route package and docs/fields.csv support
historical 37-feature research demonstrations and regression tests.
They are not the current prediction pipeline.

## Setup

From the repository root:

    export REPO_ROOT="$PWD"
    cd predictMed/backend
    python3.12 -m venv .venv
    source .venv/bin/activate
    python -m pip install -r requirements.txt \
      -r "$REPO_ROOT/detection-requirements.txt" \
      -r "$REPO_ROOT/detection-workflow-requirements.txt"
    export PYTHONPATH="$REPO_ROOT:$PWD"

Configure DATABASE_URL securely for a dedicated PostgreSQL
research database. Apply migrations:

    python -m alembic upgrade head

Obtain the pinned Stage C dataset separately.
Set PREDICTMED_STAGE_C_DATASET to its directory.

    python scripts/import_stage_c.py \
      --dataset "$PREDICTMED_STAGE_C_DATASET" \
      --confirm-synthetic-research

    python scripts/import_stage_c_model_inputs.py \
      --dataset "$PREDICTMED_STAGE_C_DATASET" \
      --confirm-synthetic-research

Use a separate ML Python environment with the model owner's
dependencies and verified trained artifacts.

    python scripts/run_db_research_dispatch.py \
      --run-id stage-c-research-001 \
      --ml-root "$REPO_ROOT" \
      --ml-python "$ML_PYTHON" \
      --models "$ML_MODELS" \
      --confirm-synthetic-research

ML_PYTHON and ML_MODELS are local paths supplied by the ML owner.

For local API access, provision a research reviewer, configure a
secure JWT_SECRET, set PREDICTMED_ENABLE_RESEARCH_DETECTION=1
and PREDICTMED_RESEARCH_REVIEWERS to the allowed username.

    python -m uvicorn app.main:app --host 127.0.0.1 --port 8001

Swagger: http://127.0.0.1:8001/docs

## Integration endpoints (prefix /api/v1)

POST /patients/{id}/assess
GET /detection/patients
GET /patients/{id}/assessment
GET /patients/{id}/assessments
GET /patients/{id}/assessments/{run_id}
GET /patients/{id}/alerts
GET /patients/{id}/prediction
GET /predictions/research-runs/latest
GET /predictions/research-runs/{run_id}
GET /predictions/research-runs/{run_id}/records

## Tests

Run from repository root:

    python -m unittest discover -s tests/detection -p 'test_*.py' -q
    python -m unittest discover -s tests/integration -p 'test_*.py' -q

From predictMed/backend:

    python -m pytest -q tests/test_canonical_store.py \
      tests/test_detection_api.py tests/test_research_prediction_store.py

Set PREDICTMED_ML_ROOT, PREDICTMED_ML_PYTHON,
PREDICTMED_ML_MODELS and PREDICTMED_STAGE_C_REFERENCE
to enable actual ML parity testing. The reference is the earlier
direct Stage C dispatch output directory.

## Validation

Stage C: 100 assessments, 40 research scores, 60 withheld,
5 delayed-result reassessments and zero clinical dispatches.

Software integration has been tested using SQLite and a local
PostgreSQL research instance. Clinical approval, production
authorization, live event ingestion, automated background jobs
and deployment validation remain pending.

Do not commit credentials, databases, private datasets,
trained model artifacts or generated results.
