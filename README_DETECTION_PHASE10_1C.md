# PredictMed Phase 10.1C — Acceptance discrepancy investigation

**Research prototype, synthetic data only.** Install after Phase 10.1B. This patch changes only the offline acceptance validator and adds six focused regression tests. No agents, production routing, clinical rules, schema, policy, ML code, backend, datasets, or oracle/expected results are changed.

## Install and verify
From the existing PredictMed-1 project, with the locally verified Phase 10.1B update installed, make a backup and review edits first.

```sh
pwd
git status --short
unzip -o ~/Downloads/PredictMed_Detection_Phase10_1C.zip -d .
python3 -m unittest discover -s tests/detection -p 'test_*.py' -q
PYTHONPATH=. python3 tests/detection/validate_detection_acceptance.py --engine langgraph --output results/detection/Acceptance_Phase10_1C.json
```

Optional strict audit:

```sh
PYTHONPATH=. python3 tests/detection/validate_detection_acceptance.py --engine python --strict --output results/detection/Acceptance_Phase10_1C_python.json
```

Strict exit 2 is expected because the prototype is not fully accepted. No data migration, new dependency, SQLite or PostgreSQL changes are needed.

## Investigation decisions

T033: original scenario says stability not confirmed; expected file requires G3a/A1; runtime deliberately only emits stable categories with stable adult routine scope (Phase 4 README and monitoring.py). Raw classification gives G3a/A1. Public schema currently contains only one G/A pair. Preserve the unknown stable categories, possible CKD/chronology review, no matrix and no ML route until clinical/contract owners decide whether to separate numerical and clinically qualified categories. The existing mismatch remains scored. Do not infer established CKD from a single result.

T084: original scenario says use latest valid authoritative version, audit both, no duplicate, revise as necessary; oracle explicitly has exact_route_union=false and no required route list on either checkpoint. The independent validator's "same route set on late predecessor" comparison between two dates was confounded by risk coverage. It is replaced by a stricter full-public-output equality comparison at the same cutoff, testing the arrival alone. In a deep-copied fixture, only the predecessor's received_at and available_at fields are moved one second after the cutoff in both envelope and lab row; lineage remains intact for validated loading. Original dataset remains unchanged. Require predecessor not-yet-visible in the counterfactual and first checkpoint, superseded in real second checkpoint, correction selected, and no old-event finding evidence. The original cross-date equality (false) remains a diagnostic. This is an audit-method correction rather than a runtime clinical fix. The overall count of scored probes is still 36, but the last T084 probe has been redefined for causal isolation; do not compare the rate as clinical improvement.

The fixed-cutoff comparison cannot prove persistent backend ingestion, event deduplication across workers, full episode identity, or clinical closure. PostgreSQL integration and clinical owner approval remain outstanding. The other Stage A discrepancies are intentionally not addressed here.
