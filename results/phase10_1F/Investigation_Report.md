# Phase 10.1F — Structured acceptance investigation

## Scope and disposition

Research prototype only. No production Detection logic, clinical guideline thresholds, dates, rules, fixtures, expected outputs, or model contract altered. A stale lifecycle audit assertion is corrected; five regression tests and a separately executable structured audit are added. All tests use synthetic Stage A cases. This phase evaluates conformance to the project's draft behavior, not clinical effectiveness or readiness.

## Results

| Measure | 10.1E | 10.1F |
|---|---:|---:|
| Unit/regression tests | 1852/1852 | 1857/1857 |
| Scenarios | 90 | 90 |
| Patients | 161 | 161 |
| Checkpoints | 177 | 177 |
| Schema valid | 177 | 177 |
| Technical checks passed (checkpoints) | 177 | 177 |
| Route predicates passed | 177 | 177 |
| Exact fixture ML status | 134 | 134 |
| Ordinary ML routes | 0 | 0 |
| Original category assertions passed | 176 | 176 |
| Complete catalog ID sets | 88 | 88 |
| Complete literal reason sets | 91 | 91 |
| Oracle evidence subset | 176 | 176 |
| Schema-limited checkpoints | 5 | 5 |
| Lifecycle checks passed | 36/36 | 39/39 |
| Partially verified lifecycle checkpoints | 10 | 7 |
| Clinical prose requiring clinical signoff | 177 | 177 |
| Structured prose predicates | Not separately measured | 380/380 |

LangGraph and Python acceptance reports match except for the engine field. LangGraph standard run exit 0; Python strict run exit 2 (research-only gating, intentional).
The structured audit traced the Python nodes with the fixture's test controls and ordinary execution separately, and checked public routes and eligibility status against the LangGraph report. All 177 checkpoints have at least one checked predicate; predicates are manually transcribed from project scenario prose and existing independent focused tests. Original prose, expected/observed values, and node evidence are retained in Clinical_Assertion_Audit.json. Clinical_Assertion_Checks.csv is a compact predicate ledger. A pass on these selected assertions does not imply all free-text clauses, literal mappings, external controls, or clinical workflows have been validated.

## Verified improvement

T020 C01–C03: Phase 10.1E already publishes DET-MON-005 APPROACHING_DUE, DUE_TODAY, and OVERDUE. The original validator still called their visibility unverified. The phase F validator now requires the exact public rule ID and status at each checkpoint, in addition to existing calendar and route checks. A mutation test removes each finding and demonstrates failure. Only these three checkpoint lifecycle records change from phase E; all other acceptance fields and input hashes are identical.

## Category mismatch T033-V01-C01

The raw numerical bins are G3a/A1 for the fixture's eGFR 52 and ACR 9. The draft monitoring logic excludes unstable/uncertain kidney function from routine stable categories, so the emitted qualified categories are G_UNKNOWN/A_UNKNOWN, chronicity is not established, and the confirmation review remains visible. No matrix frequency is assigned; no ordinary ML route is authorized. The original oracle expects raw categories and remains unchanged. This is a semantic conflict between raw observations and clinically qualified public categories, not a proven reason to change either.
**Clinical and schema owner decision:** define whether public G/A categories are raw numeric bins, qualified stable categories, or separate explicitly named fields. Preserve uncertainty, avoid using raw categories to authorize routine matrix monitoring, and approve corresponding contract and oracle changes before implementation.

## Five schema-limited checkpoints

| Checkpoint | Verified within current contract | Still unresolved and required owner |
|---|---|---|
| T075-V01-C01 | Deceased patient takes alternative care pathway; no routine care routes or ordinary ML | Versioned death/demographic context and prior work-item transfer/archive; backend and data owner |
| T075-V02-C01 | Disenrolled patient takes alternative care pathway; no routine care routes or ordinary ML | Canonical prior work-item state and transfer/archive; backend and data owner |
| T077-V01-C01 | Test double gives previous endpoint; ordinary endpoint remains unknown, monitoring unchanged | True endpoint definition and canonical target; model owner |
| T089-V01-C01 | Both clinical calendar deadlines remain 2026-11-22 and overdue | Typed independent payer reporting period; payer and data owner |
| T090-V01-C01 | Verified-cause review and unresolved external risk threshold remain visible; ordinary ML blocked | Named external risk method/version, validation provenance and approved threshold/horizon; clinical and model owner |

Separate harness objects are test-only, not canonical inputs. The T075 prior work-item context contains abstract keys, not a complete prior assessment ID/time and history. No prior work items are fabricated. T089's illustrative payer period cannot replace clinical specimen-based timing. T090's mock external KFRE context is not real KFRE validation, and the research progression model cannot substitute for it.

## Seven partially verified lifecycle checkpoints

| Checkpoint | Observable portion verified | Remaining action |
|---|---|---|
| T065-V01-C02 | Same clinical evidence finding identity and no new observed finding during reassessment | Actual durable duplicate ingestion and replay audit |
| T069-V01-C02 | Fulfillment removes pending and gap routes; prior pending route existed | Clinical closure approval and persistence |
| T075-V01-C01 | Alternative pathway with new routine action suppressed | Prior work-item transfer/archive |
| T075-V02-C01 | Alternative pathway with new routine action suppressed | Prior work-item transfer/archive |
| T084-V01-C02 | Authoritative correction and fixed-cutoff identity tested | Durable episode and ingestion audit |
| T085-V01-C02 | Internal test-specific ACR gap and no eGFR gap | Explicit public test type contract |
| T086-V01-C03 | Order fulfillment removes active gap and pending states | Clinical task closure approval |

No disappearing route is equated to a clinician-approved closure. Persistent backend behavior is not established by in-memory journal checks. T085 needs schema approval before adding a new field.

## Remaining acceptance gates and next work

- Model owner: resolve 43 fixture ML-status differences (36 unresolved vs insufficient history; four unresolved vs safety hold; two not eligible vs safety hold; one pending vs unresolved). No ordinary predictions are currently authorized. Separate safety, candidate data readiness and genuine model eligibility.
- Clinical/schema owners: resolve T033 semantics and remaining clinical/literal attribution issues. Phase 10.1E catalog/reason audit remains applicable; literal completeness scores unchanged.
- Backend/data owners: approve typed contexts and actual persistence/replay/work-item lifecycle, and integrate only after approval.
- Clinical reviewer: review all 177 checkpoints including prose clauses not selected for structured assertions. The structured audit is not independent clinical signoff.

Decision remains NOT_FULLY_ACCEPTED_RESEARCH_PROTOTYPE. No dataset or model training was performed in this patch.
