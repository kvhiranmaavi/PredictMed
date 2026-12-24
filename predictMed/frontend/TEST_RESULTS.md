# Frontend verification

Performed in the development workspace (24 December 2026).

| Check | Result |
| --- | --- |
| TypeScript type check | Passed |
| Vite production application build | Passed |
| Standalone embeddable module build | Passed |
| Desktop dashboard visual inspection | Passed |
| Five section navigation / member search | Passed |
| Expandable Detection findings | Passed |
| Available and withheld result filters | Passed |
| Simulated care tracking approval | Passed |
| Delayed-result fixture replay / two assessment history entries | Passed |
| Failed backend connection does not substitute fictional records | Passed |
| Mobile 390px viewport, no page horizontal overflow; navigation works | Passed |
| Mocked API, host-provided bearer token and embedded shell | Passed |
| Mocked API, zero score distinguished from null withheld score | Passed |
| Mocked manual assessment request contains request_id, as_of_at and trigger | Passed |
| Mocked stale-score warning and read-only live care actions | Passed |
| Uncaught browser JS errors in tested flows | None observed |

The API test used a contract-shaped **mock transport**, not a running PredictMed server or model. No clinical validity, full authentication/security audit, or real Stage C inference is claimed. The actual pinned dataset, database and model artifacts are not included in this frontend-only package.

The self-contained offline HTML preview was also opened directly from file:// and member navigation was verified without runtime errors.
