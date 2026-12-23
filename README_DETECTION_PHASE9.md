# PredictMed — Phase 9: Independent Stage A acceptance audit

This package audits the existing integrated Detection Agent. It does not modify production rules, policy, dataset, expected outputs, or architecture. No statistical accuracy or clinical validation is claimed. The only test data used is the Stage A synthetic fixture package.

## Install and run

From the existing Detection Agent feature branch, with Phases 1–8 and the existing Stage A dataset installed:

```sh
git branch --show-current
git status --short
unzip -o ~/Downloads/PredictMed_Detection_Phase9.zip -d .
PYTHONPATH=. python3 tests/detection/validate_detection_acceptance.py --engine langgraph --output results/Detection_Acceptance_local.json
```

If the data files are in one unpacked folder instead of the repository's expected directories, add `--fixture-dir /path/to/unpacked/stageA`. The default file locations match Phase 8. Use `--engine python` if LangGraph is not installed. `--strict` returns exit 2 because the current research acceptance gate is not satisfied; standard mode returns 0 when execution completes without technical invariant failures. A technical failure returns 1. This distinction lets an auditor save and read failures without false acceptance.

## Delivered files
- Offline audit runner in tests/detection/validate_detection_acceptance.py. It directly invokes the installed workflow with the manifest and test-only controls and compares with independent expected results. Neither the workflow nor runtime CLI receives the oracle.
- results/Detection_Acceptance.json: actual comparison of all 177 checkpoints, input SHA256 fingerprints, route/category/status checks, technical invariants, lifecycle probes and unmapped prose.
- results/Acceptance_Summary.txt: execution summary.
- results/Acceptance_Discrepancies.csv: explicit findings and responsible owners. Rows can overlap, and not every row represents a defect.
- This README: interpretation and next actions.

## Results from the executed LangGraph audit
| Criterion | Outcome |
|---|---:|
| Distinct T001–T090 scenario IDs | 90/90 |
| Synthetic patients | 161 |
| Assessment checkpoints | 177 |
| Valid output schema | 177/177 |
| Technical invariant group | 177/177 |
| Required/forbidden routing predicates | 177/177 |
| Exact route union required | 4 only |
| Fixture-mode exact ML status | 134/177 |
| Ordinary-mode expected ML status (including allowed alternatives) | 134/177 |
| Ordinary forbidden route predicates | 177/177 |
| Actual ordinary ML routes | 0 |
| Non-null category assertions | 176/177 |
| All catalog rule IDs present literally | 84/177 |
| All expected reason codes present literally | 91/177 |
| Findings references subset of oracle's visible ledger | 176/177 |
| Lifecycle observational probes | 35/36 |
| Lifecycle checkpoints with explicit unverified parts | 10 of 22 |
| Schema-limited checkpoints | 5 |
| Clinical-prose review pending | 177 checkpoints |

The technical group checks identity, deterministic replay, journal replay, unique finding IDs, referenced event ownership and received/available timestamps, ordinary ML block, and explicit mock-only route authorization. It does not prove clinical correctness of every selected observation. Each schema validation succeeded. The audit actually runs both fixture-mode and ordinary assessments, plus deterministic repeats. The five ML mock controls are passed solely in test mode; four other kinds of harness control are not enacted by the workflow: ingestion replay, prior work-item state, payer period, and external KFRE governance. Their limitations remain explicit. Only 4 references require full equality of the route set; all others are partial requirements.

## Discrepancy analysis

- **43 exact fixture ML status differences:** 36 expected unresolved vs actual insufficient_history, 4 expected unresolved vs actual safety_hold, 2 expected not_eligible vs actual safety_hold, 1 expected pending vs actual unresolved. Most reflect precedence between historical insufficiency, unknown model endpoint and safety/context constraints. The model owner must agree on semantics, reason mapping and exact eligibility contract. We preserve the conservative output and independent labels; do not score this as 100% acceptance.
- **T033 category mismatch:** the reference expects G3a/A1, while runtime gives G_UNKNOWN/A_UNKNOWN for the uncertain stable context. Clinical rule owners should decide whether provisional reported categories should be exposed separately from stable staging. The current schema does not distinguish these.
- **T084 lifecycle probe:** both checkpoints select corrected v2=78 and omit superseded v1=48; selected categories remain G2/A1. The exploratory check for unchanged entire route set fails because the assessment advances beyond verified risk-record coverage. The route changes from NO_ACTION_REQUIRED to DATA_QUALITY_REVIEW (RISK_HISTORY_INCOMPLETE). This is not evidence of version regression. Review the fixture's intended notion of 'unchanged' with the contract owner. Do not suppress an independent risk-quality finding simply to match the probe.
- **T068 evidence subset:** a future-effective event (already received and available) appears only in FUTURE_EFFECTIVE_EVENT and DATA_QUALITY_FUTURE_EFFECTIVE_EVENT findings, not as an accepted clinical measurement. The oracle omits it from the visible-evidence ledger. Reconcile whether DQ findings may cite rejected future-effective events. No cross-patient or not-yet-available references were found.
- **Rule and reason codes:** the oracle lists catalog IDs that can include contextual/conditional rules, and uses broader reason codes than runtime. Literal mismatches are review items, not proof of misclassification. A signed rule-by-rule and reason vocabulary mapping is still needed.
- **Unstructured clinical assertions:** preserved in audit JSON rather than counted as automatic passes. Lifecycle probes evaluate observable portions of state transitions, not clinical closure or actual event ingestion. Process-level review, independent clinical sign-off, validated model-owner prerequisites, secure backend, and real data evaluation remain necessary.

## Decision and recommended next step

**Functional integration demonstrated; full acceptance withheld.** The dataset and rules have not been rewritten to manufacture passes. Continue on the Detection Agent branch by reconciling the ML output contract with the model owner and clarifying the category/evidence/lifecycle specifications with backend and clinical stakeholders. You can prepare backend integration against the provisional response schema in parallel, but must not authorize real predictions or clinical actions. Population simulation is not required for this audit, and no new data was generated.
