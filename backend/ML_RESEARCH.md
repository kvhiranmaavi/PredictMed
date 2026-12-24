# Research prediction endpoint

`POST /api/v1/predictions/research` scores one of the twelve verified synthetic
fixtures, `B000` through `B011`. It requires an existing bearer token for an
`admin` or `doctor` account. The request does not accept clinical measurements,
does not query the patient database, and cannot score live patient records.

Example request:

```http
POST /api/v1/predictions/research
Authorization: Bearer <access-token>
Content-Type: application/json

{"member_key":"B000"}
```

Example response shape:

```json
{
  "member_key": "B000",
  "eligibility": "research_scored",
  "as_of": "2026-01-01",
  "risk_12m": 0.006922820463693302,
  "survival_at_12m": 0.9930771795363067,
  "prediction_window": "progression during months (12,24] from enrollment",
  "computed_at": "<UTC timestamp>",
  "synthetic_fixture": true,
  "research_only": true,
  "not_clinically_validated": true
}
```

At FastAPI startup the dedicated service invokes
`backend/app/services/research_prediction_worker.py` with the explicit
interpreter `models/ml-verification-workspace/.venv-ml/bin/python` (macOS/Linux) or `.venv-ml/Scripts/python.exe` (Windows).
The worker verifies all 19 workspace checksum entries and the artifact hashes
in `reference_run/models/model_metadata.json` before deserializing the saved
preprocessing and forest. It then checks the 36 ordered features and 200 trees,
and scores the verified fixture set. FastAPI validates the worker's complete
JSON response and caches the twelve results in memory. If the worker or its
interpreter is unavailable, research inference remains unavailable while other
API routes can start normally.

The model workspace is resolved from the project root. No model path or
executable can be selected through the API request. The backend process does
not import the ML-only libraries, and neither `backend/.venv` nor `.venv-ml`
needs packages installed as part of this change. The subprocess provides
dependency isolation; it is not a security sandbox.

This endpoint is a software/research replay only. The backend does not yet
provide the dated, cutoff-aware clinical observations, provenance, event history,
and independent cohort compatibility review required for live clinical
inference. The coordinated synthetic research agent replay is documented in
`AGENTS_RESEARCH.md`; it does not make the model clinically validated.
