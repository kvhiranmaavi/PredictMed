# PredictMed Detection Agent — Phase 10.1E

Research prototype. The patch requires the verified Phase 10.1D installation. It improves verified finding attributions, audits all remaining literal rule/reason discrepancies and checks the evidence role in T068. Clinical rules, eligibility thresholds, model code, fixtures, expected outcomes, and the acceptance validator are preserved. No new dependency.

## Install and run

From the existing `PredictMed-1` directory:

```sh
unzip -o ~/Downloads/PredictMed_Detection_Phase10_1E.zip -d .
python3 -m unittest discover -s tests/detection -p 'test_*.py' -q
PYTHONPATH=. python3 tests/detection/validate_detection_acceptance.py --engine langgraph --output results/detection/Acceptance_Phase10_1E.json
PYTHONPATH=. python3 tests/detection/audit_rule_mapping.py --before results/phase10_1D/Acceptance_LangGraph.json --after results/detection/Acceptance_Phase10_1E.json --output results/detection/Rule_Reason_Audit_Phase10_1E.json
```

The existing Phase 10.1D baseline report is required for the comparison. Read `results/phase10_1E/Investigation_Report.md` and the CSV/JSON ledgers. The normal acceptance audit exits 0 when technical execution succeeds. Strict audit exits 2 while full acceptance remains unresolved.

## Version behavior

The output rule version is `detection-draft-phase10.1E-v1` because new findings change the assessment payload. Assessment IDs therefore change across the version boundary, while the identities of existing findings remain stable. The process-local journal treats different assessments at the same cutoff as a conflict and preserves the existing current assessment. Backend owners must implement the established version-aware reassessment workflow before promoting changed policy/output versions in production. No data migration or database changes are included.
