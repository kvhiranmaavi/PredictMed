# PredictMed — Phase 10.1B: storage-independent Detection Agent

Research prototype; synthetic data only. This is a patch ZIP for the exact Phase 10 project archive supplied by the project owner. It does not contain the ML implementation, datasets, schemas or clinical policies because they are unchanged. It does not implement a PostgreSQL adapter.

## Installation on your Mac

Run from the existing PredictMed-1 directory. Review local changes before overwriting. Keep a backup of the original project.

```sh
pwd
git status --short
unzip -o ~/Downloads/PredictMed_Detection_Phase10_1B.zip -d .
```

ZIP extraction cannot delete files. The uploaded `agents/detection/lab_gap.py` contained only the docstring `"""Laboratory gap interfaces for the Detection Agent."""` (57 bytes) and no runtime references. If your current copy still contains only that docstring:

```sh
cat agents/detection/lab_gap.py
```

Then remove it with `rm agents/detection/lab_gap.py`. Do not delete it if your team added implementation since the uploaded archive. `testing_assessment.py` remains unchanged.

## Run regression and Stage A acceptance

```sh
python3 -m pip install -r detection-requirements.txt -r detection-workflow-requirements.txt
python3 -m unittest discover -s tests/detection -p 'test_*.py' -v
PYTHONPATH=. python3 tests/detection/validate_detection_acceptance.py --engine langgraph --output results/detection/Acceptance_Phase10_1B.json
PYTHONPATH=. python3 tests/detection/validate_detection_acceptance.py --engine python --output results/detection/Acceptance_Phase10_1B_python.json --strict
```

Normal audit exit 0 means technical execution completed, not full acceptance. Strict mode should return 2 for the unchanged unresolved acceptance gate. A technical failure returns 1.

## CLI compatibility change

Old syntax: `--journal PATH` (retired). New syntax: `--journal` without a path. The journal records state for that CLI invocation only; it is optional and no database file is created. Output assessment JSON is unchanged.

```sh
python3 run_detection.py --patient SYN-P00001 --as-of 2026-12-22T23:59:59+05:30 --profile KDIGO_ADA_DRAFT --engine langgraph --journal --output results/detection/Phase10_1B_demo.json
```

In Python, instantiate `AssessmentJournal(output_schema=...)` once per synthetic multi-assessment test. Reuse the same instance across calls to `record(result)`. The return contract (disposition, transitions, original_disposition on replay) is retained. `snapshot()` returns detached JSON-serializable assessment/current/finding/transition history. A new instance starts empty. Input IDs outside SYN- are rejected; use verified synthetic fixtures only. Same-ID changed payloads still raise an error. No automatic clinical closure, tasks or real notifications.

The in-memory lock serializes operations within a single instance. It does not coordinate workers or transactions across processes; memory is unbounded for the instance lifetime. The backend must implement persistent audit records, per-patient/profile concurrency, idempotency, lifecycle transitions, authorization and retention in PostgreSQL before real deployment. No existing journal database is migrated or deleted by this patch. The previous restart persistence test is replaced by in-memory replay and instance-isolation checks. Restart persistence is deliberately outside the local journal contract.

## Scope and review

The only runtime changes are the journal and CLI; the acceptance validator uses the same assertions with a memory journal. Previous Phase 8/10 instructions were updated. Clinical rules, datasets, configuration, ML implementation, schemas, and fixture expectations were preserved byte-for-byte. Full acceptance is not claimed. See results/phase10_1B for actual runs and report.
