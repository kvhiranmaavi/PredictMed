# PredictMed Detection Agent — Phase 7: Patient routing
Research prototype; no automatic clinical actions, priority ranking or model execution.

## Install
Requires Phases 1–6, existing Stage A fixture/manifest, Expected_Results.json and Test_Harness.json in data/test_fixtures, schemas and config. No new dependencies.

From feature/detection-agent:
```sh
git branch --show-current
git status --short
unzip -l ~/Downloads/PredictMed_Detection_Phase7.zip
unzip -o ~/Downloads/PredictMed_Detection_Phase7.zip -d .
python3 -m unittest discover -s tests/detection -p 'test_*.py' -v
```
Only routing.py, its tests, this README and comparison JSON are delivered. Inspect local modifications before extraction.

## Interface
```python
from agents.detection.routing import compose_routing
# Pass the same-assessment intermediate results from phases 1–6.
output = compose_routing(snapshot, screening, testing, monitoring, clinical, ml)
print(output["routes"])
```
Returns the shared detection_output.schema.json. No additional fields are added to response. Rule findings have deterministic patient/profile/rule/code/test IDs and visible event references. Snapshot hash excludes audit/future exclusions. Route ordering is deterministic serialization, not priority. IDs are draft stable categories; distinct clinical episodes and lifecycle persistence/reopening are future Phase 8 work. A date timer reflects next known due/approaching transition, not a universal recall schedule.

- DET-RT-001 unions simultaneous action routes, retains evidence and recommended review actions. Testing gaps and pending orders can coexist with overdue or explicitly eligible ML. Missing evidence in uncertain age/context remains review, not automatic adult testing.
- DET-CTX-001/002 flags inactive/special care for review. No new routine screening/testing/overdue/prediction on inactive patients; preserve clinical handover and DQ. Acute context/pregnancy safeguards remain independent. No actual notification/ordering.
- Phase 4 monitoring is authoritative for timing, Phase 3 owns testing evidence/order status. Existing order does not reset due.
- NO_ACTION_REQUIRED is exclusive and requires reviewed negative evidence, no unresolved clinical/ML status, no action. Pending model dependency may have no clinical route but explicit ML_ELIGIBILITY_PENDING finding and human review; no clearance.
- ML route requires explicit internal authorization and no safety conflict; mock eligible only in expressly enabled synthetic testing, with MOCK_ELIGIBLE_ROUTE_TEST finding. Never dispatch a real prediction based on display output alone. Real authorization remains zero for provided policy. No test fixtures read by runtime.
- Final output is schema validated. Findings are mapped from lower-level rule/validation outputs, with generic responsible-team review action; not individual clinical advice or validated priority.

## Validation and honest limitations
1,439 software tests passed: 1,247 prior checks plus 192 new (177 route/schema predicates and 15 focused routing checks).

Independent comparison against Expected_Results.json for 177 checkpoints:
- All 177 pass required/forbidden route predicates; exact route union is asserted by the reference for only 4 checkpoints. The rest permit additional routes.
- 134/177 exact ML status matches (43 differences): 36 unresolved expected vs insufficient history actual; 4 unresolved vs safety hold; 2 not eligible vs safety hold; 1 pending vs unresolved. The current implementation conservatively distinguishes history insufficiency/safety/unknown endpoint. Reconcile owner and clinical precedence in next integration stage rather than change expected data or silently relabel.
- 176/177 checkpoint non-null category assertions satisfied; T033 has G3a/A1 expected vs G_UNKNOWN/A_UNKNOWN actual due to uncertain stable context in Phase 4.
- 84/177 contain all listed catalog rule IDs. These lists include contextual/conditional rules, not necessarily all expected firings; full rule assertion mapping needs refinement.
- Five schema-limited fixture checkpoints remain. Clinical prose assertions, event/state-transition lifecycle, full reasons, exact timing, actual real data, population impact and clinical validation are not fully evaluated by route tests.

The JSON comparison includes every checkpoint, required/actual routes and discrepancies. Reproduce with:
```sh
PYTHONPATH=. python3 tests/detection/test_routing.py --comparison-json results/Routing_StageA_Comparison.json
```
Do not interpret passing route predicates as full end-to-end clinical acceptance. Stage 8 needs workflow integration, exact status/category reconciliation, event lifecycle and final independent acceptance report. No changes made to user's Mac or remote branch.
