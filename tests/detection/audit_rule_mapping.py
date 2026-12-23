"""Read-only review of Phase 10.1D rule and reason mismatches, with T068 probe.

Use the unchanged acceptance reports as scoring authority. A catalog reference
can describe a test of a negative condition, an internal check, or a backend
responsibility. A reference in the oracle is not proof that a finding must fire.
"""
from __future__ import annotations
import argparse
from collections import Counter
import json
from pathlib import Path

from agents.detection.data_loader import PatientDataLoader, read_json
from agents.detection.workflow import DetectionWorkflow
from audit_ml_discrepancies import trace
from validate_detection_acceptance import paths, mock_args, unique, moment

# Reviewed against catalog section 13 and original scenario assertions. Each
# entry describes why the reference is absent; none is a scoring waiver.
RULE_REVIEW = {
    'DET-CKD-002': ('conditional_or_unknown', 'Absent UACR leaves A unknown; UPCR cannot supply A category.'),
    'DET-CKD-003': ('conditional_or_unknown', 'Possible CKD finding only when abnormal compatible evidence supports it; normal, corrected, or excluded special-context cases need no such finding.'),
    'DET-CKD-004': ('conditional_or_unknown', 'Confounded specimen must not establish chronicity.'),
    'DET-CKD-006': ('conditional_or_unknown', 'Confirmed or possible CKD is represented by separate CKD evidence status, not the no-evidence/unknown branch.'),
    'DET-CNF-002': ('clinical_contract_review', 'Confounded ACR needs context review; explicit confirmation finding and timing require policy review.'),
    'DET-CNF-004': ('conditional_or_unknown', 'Chronicity reassessment is conditional on whether persistence remains unestablished.'),
    'DET-CTX-002': ('conditional_or_unknown', 'Context scope is evaluated; adult boundary and advanced G5 hold are not necessarily alternative-care routes.'),
    'DET-DQ-001': ('internal_check', 'Accepted or bounded observation passed identity/analyte/value checks; no quality issue is mandatory.'),
    'DET-DQ-002': ('internal_check', 'As-of exclusion and time-precision checks operate independently of whether a public temporal-error finding fires.'),
    'DET-DQ-003': ('internal_check', 'Version selection, distinct samples and deduplication are evaluated internally; durable ingestion/dedup remains backend work.'),
    'DET-DQ-004': ('clinical_contract_review', 'Method, special context, missing derivation inputs or incompatible evidence may prevent GFR use without emitting this exact rule family; review agreed method attribution.'),
    'DET-DQ-005': ('internal_check', 'Native-unit handling and comparison can succeed without a derived-ratio or invalid-pair finding.'),
    'DET-EVT-001': ('backend_lifecycle', 'Scenario tests re-evaluation/timer or event version behavior; local snapshot/journal checks do not establish persistent event ingestion or scheduler implementation.'),
    'DET-GAP-001': ('clinical_contract_review', 'No usable GFR may coexist with unconfirmed screening indication or scope; clarify when missing evidence should be a required-task finding.'),
    'DET-GAP-002': ('conditional_or_unknown', 'Before new diabetes diagnosis, absent ACR is not automatically an indicated gap.'),
    'DET-GAP-003': ('clinical_contract_review', 'History status is internal; rule finding emitted for applicable missing required test or attestation conflict. Unknown indication and complete external results need distinct output semantics.'),
    'DET-GAP-004': ('conditional_or_unknown', 'Verified external pair is complete, so incomplete-pair finding should not fire.'),
    'DET-ML-001': ('model_owner_review', 'Mock eligible branch has satisfied prerequisites; explicit successful prerequisite marker requires agreed output contract.'),
    'DET-ML-003': ('model_owner_review', 'Unknown prior endpoint blocks candidate before final owner function; Phase 10.1D precedence decision remains pending.'),
    'DET-MON-004': ('conditional_or_unknown', 'No known approved due date or anchor; internal due_unknown retained.'),
    'DET-MON-005': ('conditional_or_unknown', 'Not-due calendar checkpoint does not require positive due/approaching/overdue finding.'),
    'DET-MON-006': ('conditional_or_unknown', 'Other risk-screening variants do not establish a prior AKI episode or follow-up plan.'),
    'DET-ORD-001': ('conditional_or_unknown', 'Nonmatching UPCR order or no active unfulfilled matching order at this checkpoint.'),
    'DET-ORD-002': ('conditional_or_unknown', 'No collected/completed missing-result state established at this checkpoint; active uncollected or fulfilled order is distinct.'),
    'DET-ORD-003': ('conditional_or_unknown', 'Cancelled appointment alone does not revoke active order; pending order preserved.'),
    'DET-REV-001': ('negative_assertion', 'Exact boundary is explicitly forbidden to trigger the meaningful-change review.'),
    'DET-REV-002': ('negative_assertion', 'Exact treatment-change threshold is explicitly below strict trigger.'),
    'DET-REV-003': ('negative_assertion', 'Below doubling or equivalent converted values should not trigger review.'),
    'DET-REV-004': ('negative_assertion', 'Exact non-triggering boundary or equivalent converted values must not assert AKI.'),
    'DET-REV-005': ('negative_assertion', 'Advanced GFR category alone does not establish urgent clinical review.'),
    'DET-REV-006': ('conditional_or_unknown', 'Monitoring matrix references referral context but referral criteria are conditional; check observed referral reasons.'),
    'DET-REV-007': ('negative_assertion', 'Scenario explicitly excludes NICE accelerated progression criterion.'),
    'DET-RT-001': ('internal_check', 'Composition executed; pending dependency may produce no action route and explicit ML pending finding.'),
    'DET-SCR-001': ('negative_assertion', 'Age or obesity alone under selected profile must not trigger targeted screening.'),
    'DET-SCR-002': ('negative_assertion', 'Before diagnosis becomes visible, diabetes indication must not fire.'),
}

REASON_REVIEW = {
    'OWNER_CONTRACT_OR_REQUIRED_HISTORY_UNRESOLVED': ('owner_contract_and_precedence', 'Broad fixture label combines multiple distinct blockers; preserve actual history, CKD/endpoint and contract reasons pending owner decision.'),
    'NO_VERIFIED_EXISTING_CKD': ('owner_contract_and_precedence', 'Safety hold wins before CKD verification in these two cases; covered by Phase 10.1D.'),
    'DRAFT_CONTEXT_SAFETY_HOLD': ('wording_equivalence_candidate', 'Specific runtime CLINICAL_OR_SPECIAL_CONTEXT_HOLD is observed; approve vocabulary mapping before aliasing.'),
    'INSUFFICIENT_OR_UNVALIDATED_HISTORY_SCHEDULE': ('wording_equivalence_candidate', 'Runtime differentiates insufficient distinct dates and exact required point missing.'),
    'PEDIATRIC_OUTSIDE_RESEARCH_SCOPE': ('wording_equivalence_candidate', 'Runtime ADULT_MODEL_NOT_APPLICABLE matches child exclusion concept.'),
    'INACTIVE_CARE_SCOPE': ('wording_equivalence_candidate', 'Runtime CARE_INACTIVE records care-status exclusion.'),
    'MOCK_CONTEXT_ONLY': ('mock_metadata', 'Fixture-only control provenance is metadata and isolated from ordinary mode; not a clinical blocker reason.'),
    'MOCK_PRIOR_TARGET_EVENT': ('mock_metadata', 'Mock endpoint evidence leads to PRIOR_TARGET_EVENT; source is test-only.'),
    'INSUFFICIENT_REQUIRED_OBSERVATIONS': ('wording_equivalence_candidate', 'Runtime INSUFFICIENT_DISTINCT_HISTORY identifies missing required history.'),
    'MOCK_OWNER_APPROVED': ('mock_metadata', 'MOCK_FUNCTION_ELIGIBLE and MOCK_APPROVED_FOR_ROUTE_TEST encode isolated test double; no owner approval of live model inferred.'),
}


def t068_probe(state, oracle):
    """Separate accepted evidence from visible quarantined provenance."""
    snapshot = state['snapshot']
    result = state['result']
    ledger = set(oracle['visible_event_refs'])
    exception_ids = {x['event_id'] for x in oracle['validation_exceptions']
                     if x['code'] == 'future_observation' and x['intentional']}
    cutoff = moment(result['as_of_at'])
    accepted = {row['event_id'] for rows in snapshot['tables'].values() for row in rows}
    review = {row['event_id'] for rows in snapshot['review_tables'].values() for row in rows}
    findings = result['clinical_assessment']['findings']
    refs = {eid for f in findings for eid in f['evidence_refs']}
    extra = refs - ledger
    quality_codes = {('DET-DQ-002','FUTURE_EFFECTIVE_EVENT'), ('DET-RT-001','DATA_QUALITY_FUTURE_EFFECTIVE_EVENT')}
    checks = {}
    for eid in sorted(extra):
        envelope = snapshot['review_events'].get(eid, {})
        uses = [f for f in findings if eid in f['evidence_refs']]
        checks[eid] = {
            'intentional_exception': eid in exception_ids,
            'review_only': eid in review and eid not in accepted and eid not in snapshot['selected_events'],
            'received_and_available': bool(envelope) and moment(envelope['received_at']) <= cutoff and moment(envelope['available_at']) <= cutoff and envelope['patient_id'] == result['patient_id'],
            'quality_findings_only': bool(uses) and all((f['rule_id'],f['status']) in quality_codes for f in uses),
            'future_effective_issue': any(f['code']=='FUTURE_EFFECTIVE_EVENT' and eid in f['event_ids'] for f in snapshot['findings']),
            'excluded_from_test_evidence': all(eid not in item['event_ids'] for t in state['testing']['tests'].values() for item in t['recorded_evidence']),
            'excluded_from_categories': all(eid not in item['event_ids'] for item in state['monitoring']['categories'].values()),
            'excluded_from_model_points': all(eid not in c['event_ids'] for p in state['eligibility']['required_points'] for c in p['candidates']),
        }
    acr = state['testing']['tests']['uACR']
    appointment = bool(acr['orders']) and any(o['state']=='scheduled' and o['event_id'] in accepted for o in acr['orders'])
    passed = (extra == exception_ids and bool(extra) and all(all(c.values()) for c in checks.values())
              and appointment and not acr['result_available'] and acr['gap'] and acr['pending_followup']
              and state['monitoring']['A']=='A_UNKNOWN' and 'ML_PREDICTION' not in result['routes'])
    return {'literal_extra_refs':sorted(extra),'checks':checks,'scheduled_appointment_retained':appointment,
            'result_available':acr['result_available'],'gap':acr['gap'],'passed':passed}


def audit(before, after, fixture_dir=None):
    p=paths(fixture_dir)
    cases=unique(read_json(p['manifest'])['assessments'],'expected_output_ref')
    oracle=unique(read_json(p['expected'])['expected_results'],'expected_output_ref')
    mocks=unique([c for c in read_json(p['harness'])['test_controls_only'] if c['kind']=='ML_TEST_DOUBLE'],'expected_output_ref')
    old=unique(before['checkpoints'],'ref'); new=unique(after['checkpoints'],'ref')
    if set(old)!=set(new) or set(new)!=set(cases):raise ValueError('Incomplete checkpoint audit')
    if before['input_sha256']!=after['input_sha256']:raise ValueError('Acceptance input changed')
    wf=DetectionWorkflow(PatientDataLoader.from_json(p['input'],p['schema']),policy_path=p['policy'],ml_path=p['ml_policy'],output_schema=p['output_schema'])
    rules=[]; reasons=[]; probe=None
    for ref in sorted(old):
        b=old[ref]; a=new[ref]; case=cases[ref]
        if not (b['catalog_rule_ids_missing'] or b['literal_reason_codes_missing'] or case['test_id']=='T068'):continue
        s=trace(wf,case,mock_args(case,mocks.get(ref))); result=s['result']
        actual={f['rule_id'] for f in result['clinical_assessment']['findings']}
        if set(oracle[ref]['rule_ids'])-actual!=set(a['catalog_rule_ids_missing']):raise ValueError('Rule report mismatch '+ref)
        if set(result['prediction_eligibility']['reason_codes'])!=set(a['actual_reason_codes']):raise ValueError('Reason report mismatch '+ref)
        evidence={'findings':result['clinical_assessment']['findings'], 'clinical':s['clinical'],
                  'screening':s['screening'], 'tests':s['testing']['tests'], 'monitoring':s['monitoring'],
                  'snapshot_issues':s['snapshot']['findings'], 'excluded_events':s['snapshot']['audit']['excluded_event_reasons'],
                  'ml_history':s['eligibility']['history_status'], 'endpoint':s['eligibility']['endpoint_status'],
                  'model_contract_ready':s['eligibility']['model_contract_ready'], 'mock_only':s['eligibility']['mock_only']}
        for rule in b['catalog_rule_ids_missing']:
            if rule not in a['catalog_rule_ids_missing']:
                disposition,note='corrected_attribution','Existing evaluated evidence now emits the catalog finding; clinical decision preserved.'
            else: disposition,note=RULE_REVIEW[rule]
            rules.append({'ref':ref,'rule_id':rule,'disposition':disposition,'review':note,
                          'assertions':oracle[ref]['clinical_assertions']+oracle[ref]['additional_assertions'],'observed':evidence})
        for code in b['literal_reason_codes_missing']:
            disposition,note=REASON_REVIEW[code]
            reasons.append({'ref':ref,'expected_reason':code,'actual_reasons':a['actual_reason_codes'],
                            'expected_status':a['ml_expected'],'actual_status':a['ml_actual'],'disposition':disposition,'review':note,
                            'history_status':evidence['ml_history'],'endpoint_status':evidence['endpoint'],'mock_only':evidence['mock_only']})
        if case['test_id']=='T068':probe=t068_probe(s,oracle[ref])
    if probe is None or not probe['passed']:raise ValueError('T068 provenance probe failed')
    return {'checkpoint_count':len(old),'rule_occurrences':len(rules),'reason_occurrences':len(reasons),
            'rule_dispositions':dict(Counter(x['disposition'] for x in rules)),
            'reason_dispositions':dict(Counter(x['disposition'] for x in reasons)), 't068':probe,
            'rule_rows':rules,'reason_rows':reasons}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--before',type=Path,required=True)
    parser.add_argument('--after',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args(); result=audit(read_json(args.before),read_json(args.after));args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({k:v for k,v in result.items() if k not in {'rule_rows','reason_rows'}},indent=2))

if __name__=='__main__':main()
