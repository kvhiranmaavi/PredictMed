# PredictMed Detection Agent — Phase 8: integrated workflow

Research prototype only. Install on the Detection Agent feature branch after Phases 1–7. The existing Stage A inputs/configuration/schemas are unchanged. No old Lab-Gap code, ROUTE patient rows, population simulation, Priority Agent, or model inference is included.

## Install and test

From the root of your existing repository:

```sh
git branch --show-current
git status --short
unzip -l ~/Downloads/PredictMed_Detection_Phase8.zip
unzip -o ~/Downloads/PredictMed_Detection_Phase8.zip -d .
python3 -m pip install -r detection-workflow-requirements.txt
python3 -m unittest discover -s tests/detection -p 'test_*.py' -q
```

Inspect local changes before extraction. This package replaces the workflow/CLI stubs (if present) and adds a journal, tests, dependency file, this README and reports. Existing agent modules are not replaced. LangGraph is optional for the reference Python engine but needed for the LangGraph parity test and graph execution. Tested with LangGraph 1.3.6; the dependency file allows compatible 1.x releases.

## Run the Detection Agent

```sh
python3 run_detection.py --all --as-of 2026-12-22T23:59:59+05:30 --engine langgraph --output results/detection/assessments.json
```

Use `--engine python` for the deterministic reference engine if LangGraph is unavailable. The selected engine is explicit and has no runtime fallback. Use `--patient PATIENT_ID` instead of `--all`, and optionally `--profile PROFILE_NAME`. By default the CLI reads the project draft policy profile from config and the functional JSON; use --help for custom input/schema/policy paths. The requested cutoff must have a timezone. The one-cutoff batch does not replace the 177 checkpoint tests, which use the individually specified dates/profiles.

The output JSON wrapper has a run summary and assessment_results; each row conforms to detection_output.schema.json. Routes are nonexclusive and their order is not a priority score.

## Backend handoff

```python
from agents.detection.workflow import DetectionWorkflow

workflow = DetectionWorkflow.from_files(engine="langgraph")
response = workflow.assess(patient_id, as_of_at)
```

The graph uses StateGraph, a typed state, seven explicit nodes, START/END and compiled invocation. Sequence: build/validate point-in-time snapshot → screening → testing status → monitoring → clinical review → ML eligibility → routing/output validation. The reference Python engine runs the same seven node functions. The snapshot step incorporates Phase 1 validation; all Phase 1–7 logic is reused. Runtime does not read Expected_Results, Scenario_Manifest or Test_Harness. Synthetic controls require explicit test opt-in in the Python API; not exposed on CLI. The model adapter is an interface, not inference or a real prediction handoff with the existing draft policy.

For a new data event, backend must ingest/normalize/deduplicate records and provide a refreshed canonical input bundle. Construct a new workflow using that bundle and call assess at the new cutoff. The next_reassessment_at field is a scheduling hint; there is no background listener/timer, external EHR connection, job queue or actual order dispatch. Policy files must remain unchanged during a workflow run.

## Optional local synthetic audit journal

Phase 10.1B supersedes the old path-based journal: add `--journal` (no path) to enable a process-local in-memory synthetic research journal. It resets on process exit; durable audit history belongs to the PostgreSQL backend. Run only against verified synthetic data; the code additionally rejects IDs outside the SYN- prefix. Do not commit generated patient records to the shared Git repository.

The journal atomically records individual assessments and compares stable finding identities in the newest snapshot for a patient/profile. Exact replay adds no duplicate records. Earlier assessments are retained as historical; distinct results at identical UTC cutoff are recorded as conflicts without overwriting current state. A finding is observed, evidence_changed, reobserved, or marked not_observed_review/handover_review when no longer seen. Disappearing evidence never proves clinical resolution. Different clinical episodes, cross-profile reconciliation, authorized conflict resolution, secure production audit/access control and transaction/outbox integration remain out of scope. Batch writes are atomic per assessment, not all-or-nothing across patients.

## Validation boundaries

See results/Workflow_Tests.txt, Full_Detection_Tests.txt and CLI_Summary.json. The Stage A checkpoint tests exercise explicit test-only controls, and compare workflow outputs with Phase 7's routing implementation and independent required/forbidden route predicates. The ordinary-mode test checks that no synthetic patient receives an ML route under the provisional policy. A graph parity test covers all 177 checkpoints. These are software tests, not clinical validation.

Outstanding Phase 7 comparisons were not changed to manufacture passes: 43 exact ML status differences (owner must reconcile precedence/unknown endpoint vs historical insufficiency and safety holds), one category difference T033 (uncertain stable context), 93 checkpoints without all listed catalog IDs (conditional rule interpretation requires review), and five schema-limited checkpoints. Only four checkpoints demand an exact route union. No claim of full Stage A acceptance, real-world performance or clinical safety. The exact 37 features, imputation policy, target definition, window tolerance, versioned eligibility callable and clinical approvals are still unresolved. No genuine ML-eligible declaration for the provided policy.
