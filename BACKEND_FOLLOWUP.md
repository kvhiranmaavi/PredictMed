# Follow-up backend contract v1

Use predictmed_agents.followup.Policy and FollowUpAgent. The only integration boundary is Python data serializable as finite JSON. No service, database, authentication, delivery, or scheduler is provided. Never expose the synthetic runner as a backend endpoint.

    agent = FollowUpAgent(Policy(**approved_config))
    result = agent.process(event, plan=current_plan, prior_event=prior,
                           authorized_reviewer=verified_permission)

Supply a version string, intervals_days mapping from care route to positive integer days, reminder_days (nonnegative integer), overdue_escalation_days (positive integer), egfr_decline_pct and risk_increase_pp (each a number in (0,100] or null to disable). Pin one immutable policy version per plan and explicitly reconcile migrations. Never deploy followup_demo.json as clinical policy.

## Inputs

Every event needs nonempty string id, patient, cohort (clinical or synthetic), type and at (offset-aware ISO 8601 availability timestamp). Use stable tenant/cohort-scoped event IDs. For proposal only, plan is None and event id becomes plan id. Every later event needs plan_id and the trusted current plan. Submit in availability order, preserving source order for ties. Reconcile late events upstream.

* proposal(summary, queue, plan_id=..., decision_id=..., at=...) in followup_adapter accepts one clinical_reasoning result and the entire matching prioritize output. It emits propose with priority equal to route, care_decision_id and monitoring containing summary, care and allocation. Require a real care decision reference. Verify source provenance, patient, cutoff and evidence upstream. Retain missing values as null or absent. Allocation alone grants no approval.
* approve requires due at or after event time. reject and cancel need no other payload. schedule uses the approved due. reschedule requires a replacement due. complete requires completion_evidence_id. All six require reviewer_id set from a trusted authenticated principal and authorized_reviewer=True after backend permission checks. Never copy authorization or identity from client JSON.
* tick evaluates approved schedules. Supply current availability time. Reminder window includes due time. Positive delay is overdue. Escalation starts at configured delay. Tasks remain proposals.
* new_lab requires evidence_id and optionally previous_egfr and current_egfr in matching units. Decline percent equals 100 times (previous minus current) divided by previous. A missing pair produces no metric. Reassessment requests do not execute inference.
* prediction_event(previous, current, plan_id=..., event_id=...) expects patient, cohort, endpoint, model_version, horizon_months=12, at and risk_12m on both snapshots plus current evidence_id. Use trusted model metadata and ordered snapshots. Missing probabilities yield missing_evidence. Otherwise the adapter sets comparable=True and previous_risk/current_risk for new_prediction. Change in percentage points equals 100 times current minus previous probability, with subtraction before multiplication.
* admission, missed_appointment and missing_evidence require evidence_id. No inferred evidence or autonomous action. The supplied engine accepts evidence events even after closure. Route late evidence to human reconciliation if the plan is closed.

Proposed can become approved, rejected or cancelled. Approved can become scheduled or cancelled. Scheduled can become completed, overdue or cancelled. Overdue can become completed, scheduled or cancelled. Reschedule also supports approved and scheduled. queue(plans, cohort, priority_order) returns scheduled and overdue copies sorted by ascending route rank, UTC due and unique plan ID.

## Outputs and backend responsibilities

Result contains plan, tasks, task_ids, event_json and audit. See followup_results/plans.json, tasks.json and audit.json for actual examples. Plan includes id, patient, cohort, priority, state, care_decision_id, policy_version, proposed_due, due (nullable), monitoring, last_at, requires_human_review and optional last_metrics or completion_evidence_id. Each task contains id, plan_id, patient, cohort, kind, reason, created_at, status proposed and requires_human_review true. Kinds include reminder, overdue, escalation, reassessment and information_request. All outbound actions require separate human approval. Audit includes event_id, patient, cohort, event_type, at, reviewer_id and policy_version. Offline audit rows additionally include state, task_ids and event_json.

Backend must isolate tenant and cohort, validate payloads, authenticate and authorize before lookup, supply trusted snapshots, and protect sensitive event JSON. Atomically check plan version and unique event ID, persist new plan, audit, unique tasks and prior record {event_json: result.event_json, result: result}. For an exact retry return the stored result without rewriting state or dispatching tasks. A different event body under the same ID is a collision. Scope deterministic task IDs by tenant and cohort. On version conflict reload and reconcile. Validation, timestamp, missing-field or permission exceptions must abort writes. No automatic retries of rejected clinical decisions.
