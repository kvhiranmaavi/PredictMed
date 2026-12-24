# PredictMed — clinical and integration acceptance record

Status: **PENDING HUMAN REVIEW / RESEARCH ONLY**

Do not change the provisional Detection policy to approved, activate clinical
dispatch, score actual patients, or make clinical or lending decisions based
on this record. The clinical reviewer must independently evaluate the actual
clinical rules and population appropriateness; this is a review protocol,
not a set of new medical recommendations.

## Evidence package

| Evidence | Existing result | Required reviewer action |
|---|---|---|
| Phase 10.1F regression | 1857 automated tests passed | Verify source revision and acceptance evidence |
| Scenario acceptance | 90 scenarios, 177 checkpoints; 380 structured checks passed | Read clinical prose, review outstanding limitations and discrepancies |
| Stage B large run | 1000 fictional patients assessed; no predictions dispatched | Review missing information and held cases |
| Latest workflow handoff | 120 fictional patients; 225 review handoffs | Reconcile findings and evidence references; review missing diagnosis/status/plan mapping |
| Updated model | JSN2009, 36 selected features, 12-month horizon | ML owner verifies artifact, endpoint and intended population; no clinical claim from software parity |
| Linked model replay | 12 fictional baseline-compatible members | Run actual joint invocation; compare with independent replay and inspect withheld cases |
| Review dashboard | Read-only local prototype | Reviewer checks comprehensibility, no misleading risk labels, no unauthorized actions |

## Required independent sign-offs

Record decision as ACCEPT FOR RESEARCH / REVISE / REJECT. Real clinical
approval is separate and requires an appropriate clinical governance process.

- Clinical reviewer: identity, role, date, reviewed source revision, rules and
  scenario identifiers, observed discrepancies, missing-data handling,
  equation comparability, safety-context handling, scheduling/pending tests,
  clinical wording, unresolved cases, disposition, signature.
- Model owner: source revision, exact model/data hashes, population and
  endpoint definition, input units/coding, missingness/abstention rules,
  normalization, appropriate use of JSN2009 and benchmark evaluation;
  independent parity evidence and remaining compatibility restrictions.
- Backend owner: API contract and evidence reference traceability, patient
  identity, temporal cutoff, durable idempotency and lifecycle design,
  authentication/authorization, audit/access/retention policies.
- Project lead: final scope of research demonstration, open risks, signed
  decisions, approved test environment and no unsupported claims.

## Review checklist

- [ ] Reviewer confirms scope and version of clinical rule catalog.
- [ ] All 177 clinical prose checkpoints individually reviewed and recorded.
- [ ] Existing category/oracle/schema/lifecycle gaps documented and adjudicated.
- [ ] Missing values and unverified diagnosis/history not treated as negatives.
- [ ] Source eGFR equation preserved; clinical comparability and model input
      readiness not conflated.
- [ ] Model's actual preparation and eligibility states retained.
- [ ] No prediction or probability displayed for withheld S workflow cases.
- [ ] Real clinical readiness criteria and source-to-feature mapping approved
      independently; not inferred from synthetic replay.
- [ ] No automatic testing, treatment, follow-up, discharge, alert, lending
      or capacity decisions authorized by demo.
- [ ] Appropriate privacy/security and independent evaluation completed
      before any live deployment.

## Sign-off record (complete externally)

| Reviewer | Role | Date / version | Decision | Findings and actions |
|---|---|---|---|---|
| Pending | Clinical | Pending | Pending | Pending |
| Pending | ML model owner | Pending | Pending | Pending |
| Pending | Backend | Pending | Pending | Pending |
| Pending | Project lead | Pending | Pending | Pending |

No clinical authorization or approval has been granted by this document.
