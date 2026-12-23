# PredictMed Detection Phase 10.1F

Apply over a verified Phase 10.1E checkout. This patch changes the acceptance validator and adds a structured scenario audit and regression tests. It does not change the Detection runtime, data, clinical policy, rule catalog, schema, ML eligibility contract, or expected results.

## Install and reproduce

From the PredictMed repository root on macOS:

```bash
unzip -o ~/Downloads/PredictMed_Detection_Phase10_1F.zip -d .
python3 -m unittest discover -s tests/detection -p 'test_*.py' -q
PYTHONPATH=. python3 tests/detection/validate_detection_acceptance.py --engine langgraph --output results/detection/Acceptance_Phase10_1F.json
PYTHONPATH=. python3 tests/detection/audit_clinical_assertions.py --acceptance results/detection/Acceptance_Phase10_1F.json --output results/detection/Clinical_Assertion_Audit_Phase10_1F.json
```

Use the existing installed dependencies and Stage A fixtures. Both engine reports and the detailed audit produced during patch development are supplied under results/phase10_1F. The audit is a finite collection of explicitly transcribed scenario predicates, not a complete review of all free-text claims or a clinical approval. Its exit code is 2 if any structured predicate fails. The acceptance validator retains its research-only decision and returns 2 in strict mode even when technical tests pass.

Read results/phase10_1F/Investigation_Report.md for pending owner decisions. Do not change the original oracle merely to achieve a passing score.
