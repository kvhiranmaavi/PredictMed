# PredictMed Phase 10.1D — ML eligibility discrepancy audit

Research prototype using synthetic Stage A fixtures. Apply this additive patch after Phase 10.1C. There are two new offline audit/test modules, plus reports. The existing clinical rules, runtime, configuration, schema, fixture expectations and ML source are preserved. No verified runtime defect was established by the 43 status discrepancies. The model-owner contract is still provisional.

## Install and reproduce

From the existing PredictMed-1 folder with Phase 10.1C installed:

```sh
unzip -o ~/Downloads/PredictMed_Detection_Phase10_1D.zip -d .
python3 -m unittest discover -s tests/detection -p 'test_*.py' -q
PYTHONPATH=. python3 tests/detection/validate_detection_acceptance.py --engine langgraph --output results/detection/Acceptance_Phase10_1D.json
PYTHONPATH=.:tests/detection python3 tests/detection/audit_ml_discrepancies.py --acceptance results/detection/Acceptance_Phase10_1D.json --output results/detection/ML_Discrepancy_Audit.json
```

Use the existing `detection-requirements.txt` and `detection-workflow-requirements.txt` if dependencies are missing. The regression tests rely on the baseline acceptance report supplied in Phase 10.1C. The new audit uses the actual Stage A node outputs and compares them against the supplied acceptance file; no expected value is passed into the runtime apart from the existing explicitly isolated test doubles. The default fixture files are resolved through the existing validator. Normal acceptance exit 0 confirms audit execution; strict audit exit 2 confirms unresolved acceptance.

## Read the results

- `results/phase10_1D/Investigation_Report.md` describes findings, source evidence and required decisions.
- `ML_Discrepancy_Audit.csv` provides all 43 cases in a compact review table.
- `ML_Discrepancy_Audit.json` includes separate clinical findings, history/endpoint readiness and ML eligibility for both ordinary and fixture executions, including selected lab evidence, required dates, excluded records, model contract status and the 37 documented features.
- `Acceptance_LangGraph.json` and `Acceptance_Python.json` contain all 177 checkpoint reports. `Source_Integrity.json` verifies the preserved code and inputs.

The audit is offline and does not change prediction routing. Do not treat a three-point history or a successful fixture test as approval to call the model. Finish the open model-owner decisions before changing eligibility precedence or dispatch behavior.
