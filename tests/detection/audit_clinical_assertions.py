"""Structured, partial verification of original Stage A clinical prose.

Checks are manually transcribed from the scenario descriptions and existing
independent focused tests. They cover observable draft behavior, not every
clause of prose, actual clinical decisions, or persistent backend workflows.
"""
from __future__ import annotations
import argparse
from collections import Counter
from pathlib import Path
import json

from agents.detection.data_loader import PatientDataLoader, read_json
from agents.detection.workflow import DetectionWorkflow
from agents.detection.monitoring import classify_g, classify_a, load_monitoring_policy
from audit_ml_discrepancies import trace
from audit_rule_mapping import t068_probe
from validate_detection_acceptance import paths, unique, mock_args

PAIR=['eGFR','uACR']
ANNUAL={'eGFR':12,'uACR':12}
MATRIX={'G1':(1,1,3),'G2':(1,1,3),'G3a':(1,2,3),'G3b':(2,3,3),'G4':(3,3,'4+'),'G5':('4+','4+','4+')}
G_BOUNDARIES={'90':'G1','89.99':'G2','60':'G2','59.99':'G3a','45':'G3a','44.99':'G3b','30':'G3b','29.99':'G4','15':'G4','14.99':'G5'}
A_BOUNDARIES={'29.99_mg/g':'A1','30_mg/g':'A2','299.99_mg/g':'A2','300_mg/g':'A3','2.99_mg/mmol':'A1','3_mg/mmol':'A2','29.99_mg/mmol':'A2','30_mg/mmol':'A3'}


def scenario_checks(case,state,oracle,normal,policy_path):
    ref=case['expected_output_ref']; t=case['test_id']; pos=case['checkpoint_order']; variant=int(ref.split('-')[1][1:]); name=case['variant_name']
    s=state['screening']; ts=state['testing']; m=state['monitoring']; c=state['clinical']; e=state['eligibility']; snap=state['snapshot']; r=state['result']
    g,a=[ts['tests'][k] for k in PAIR]; gm,am=[m['routine_tasks'][k] for k in PAIR]
    codes={f['code'] for f in c['findings']}; m_codes={f['code'] for f in m['findings']}; route=set(r['routes']); checks=[]
    def check(label,actual,expected=True):
        checks.append({'assertion':label,'expected':expected,'actual':actual,'pass':actual==expected})
    def found(code,expected=True):check('clinical finding '+code,code in codes,expected)
    def gaps(egfr,acr):check('per-test gaps',[g['gap'],a['gap']],[egfr,acr])
    def due(task,date,status):check('due date',task['due_date'],date);check('due status',task['due_status'],status)
    def available(egfr,acr):check('per-test result availability',[g['result_available'],a['result_available']],[egfr,acr])
    def both(k,expected):check(k,[g[k],a[k]],expected)
    def no_ml():check('no ordinary prediction', 'ML_PREDICTION' not in normal['result']['routes'] and not normal['eligibility']['prediction_authorized'])

    if t=='T001':check('no recorded CKD evidence',c['ckd_evidence_status'],'NO_EVIDENCE_IN_AVAILABLE_RECORDS');gaps(False,False);check('G/A',[m['G'],m['A']],['G1','A1'])
    elif t=='T002':check('unknown risk',s['risk_indication'],'unknown');check('unknown CKD',c['ckd_evidence_status'],'UNKNOWN_CKD_STATUS');both('history_status',['HISTORY_UNKNOWN','HISTORY_UNKNOWN'])
    elif t in {'T003','T004'}:check('pair indicated',s['indicated_tests'],PAIR);gaps(True,True);check('no universal interval',s['routine_interval_months'],{})
    elif t=='T005':check('age/obesity alone not indicated',s['risk_indication'],'not_indicated_in_record');gaps(False,False)
    elif t=='T006':check('annual indication',s['routine_interval_months'],ANNUAL);gaps(True,True);check('no invented deadline',[gm['due_date'],am['due_date']],[None,None])
    elif t=='T007':check('T1 indication boundary',s['indicated_tests'],[] if pos==1 else PAIR);check('annual interval',s['routine_interval_months'],{} if pos==1 else ANNUAL)
    elif t=='T008':check('unknown duration','DURATION_UNKNOWN' in s['review_reasons']);check('no invented interval',s['routine_interval_months'],{})
    elif t=='T009':check('independent HTN indication','SYN:HTN' in s['risk_reasons']);check('pair indicated',s['indicated_tests'],PAIR);check('no generic interval',s['routine_interval_months'],{})
    elif t=='T010':check('medication indication',s['indicated_tests'],['eGFR']);check('GFR overdue',gm['due_status'],'overdue');check('ACR not independently indicated',a['indicated'],False)
    elif t=='T011':gaps(True,False);check('no GFR derived',g['result_available'],False)
    elif t=='T012':gaps(False,True);check('ACR unknown',m['A'],'A_UNKNOWN');check('annual minimum',m['annual_minimum_draft'])
    elif t=='T013':gaps(True,False);check('unknown GFR',m['G'],'G_UNKNOWN')
    elif t=='T014':check('claim history',g['history_status'],'COMPLETED_RESULT_UNAVAILABLE');check('no numeric GFR',g['result_available'],False);check('reconciliation',g['result_reconciliation_needed'])
    elif t=='T015':both('history_status',['CONFIRMED_NOT_TESTED_WINDOW_ONLY']*2);check('attested interval',[[x['start'],x['end']] for v in (g,a) for x in v['not_tested_attestations']],[['2026-01-01','2026-12-22']]*2)
    elif t=='T016':available(True,True);check('no gap',ts['pair_status'],'both_results_recorded');check('specimen calendar due',[gm['due_date'],am['due_date']],['2027-12-10']*2)
    elif t=='T017':check('no due date',[gm['due_date'],am['due_date']],[None,None]);check('plan review','PLAN_UNSPECIFIED' in m_codes)
    elif t=='T018':gg,aa=name.split('A');check('matrix profile frequency',m['matrix_suggested_assessments_per_year'],MATRIX[gg][int(aa)-1]);check('no automatic matrix deadline',m['matrix_is_automatic_due_date'],False)
    elif t=='T019':check('GFR overdue',gm['due_status'],'overdue');check('ACR gap/unknown',[a['gap'],m['A']],[True,'A_UNKNOWN']);check('interim plan review','CATEGORY_INCOMPLETE_PLAN_REVIEW' in m_codes)
    elif t=='T020':due(gm,'2026-12-22',['approaching_due','due_today','overdue'][pos-1]);check('ACR current',am['due_status'],'not_due')
    elif t=='T021':due(gm,'2027-02-28' if variant==1 else '2028-02-29',(['due_today','overdue'] if variant==1 else ['not_due','due_today','overdue'])[pos-1])
    elif t=='T022':due(gm,'2026-12-01','overdue');check('signed plan source',gm['due_source'],'clinician_plan_date')
    elif t=='T023':task=m['separate_tasks'][0];check('separate AKI task',task['task'],'AKI_followup');due(task,'2026-12-01','overdue');check('minimum surveillance',task['minimum_surveillance_years'],3)
    elif t=='T024':check('overdue',am['due_status'],'overdue');check('pending scheduled and no duplicate',[a['pending_followup'],a['avoid_duplicate_order'],a['orders'][0]['state']],[True,True,'scheduled'])
    elif t=='T025':check('ACR gap remains',a['gap']);check('UPCR not matching ACR order',[a['pending_followup'],a['avoid_duplicate_order']],[False,False])
    elif t=='T026':check('collected pending',[a['gap'],a['orders'][0]['state']],[True,'result_pending'])
    elif t=='T027':check('reopened gap without pending',[a['gap'],a['pending_followup']],[True,False])
    elif t=='T028':check('active replacement/pending',[a['gap'],a['pending_followup'],a['avoid_duplicate_order']],[True,True,True]);check('no scheduled appointment',any(x['state']=='scheduled' for x in a['orders']),False)
    elif t=='T029':check('native numeric G boundary',m['G'],G_BOUNDARIES[name.removeprefix('egfr_')])
    elif t=='T030':check('native A boundary',m['A'],A_BOUNDARIES[name]);
    elif t=='T031':check('bounded evidence kinds',[g['recorded_evidence'][0]['kind'],a['recorded_evidence'][0]['kind']],['bounded','bounded']);check('unknown G',m['G'],'G_UNKNOWN');check('no exact history',e['history_status'],'insufficient_history')
    elif t=='T032':check('possible CKD with chronicity',[c['ckd_evidence_status'],c['chronicity_status']],['POSSIBLE_CKD','supported'])
    elif t=='T033':
        labs={x['code']:x for x in snap['tables']['lab_observations']};check('raw numerical bins only',[classify_g(labs['SYN:EGFR']),classify_a(labs['SYN:UACR'],load_monitoring_policy(case['policy_profile'],policy_path))],['G3a','A1']);check('stable scope not established',m['stable_routine_scope'],False);check('stable public category withheld',[m['G'],m['A']],['G_UNKNOWN','A_UNKNOWN']);check('possible CKD and no chronicity',[c['ckd_evidence_status'],c['chronicity_status']],['POSSIBLE_CKD','not_established']);found('CONFIRM_GFR_REVIEW');check('no monitoring matrix',m['matrix_suggested_assessments_per_year'],None);no_ml()
    elif t=='T034':check('calendar/90-day chronicity boundary',c['chronicity_status'],['not_established','supported','not_established','supported'][variant-1])
    elif t=='T035':check('no persistence',c['chronicity_status']=='supported',False);check('acute concern',c['possible_aki'])
    elif t=='T036':check('possible CKD, structural evidence',[c['ckd_evidence_status'],c['chronicity_status']],['POSSIBLE_CKD','supported'])
    elif t=='T037':check('documented CKD preserved',c['ckd_evidence_status'],'DOCUMENTED_CONFIRMED_CKD');check('minimum monitoring',m['annual_minimum_draft'])
    elif t=='T038':found('CONFIRM_GFR_REVIEW');check('separate confirmation task',[(x['task'],x['due_status']) for x in m['separate_tasks']],[('confirmatory_GFR','overdue')])
    elif t=='T039':found('CONFIRM_ACR_REVIEW');check('A2',m['A'],'A2')
    elif t=='T040':found('ALBUMINURIA_PERSISTENCE_SUPPORTED');check('chronicity',c['chronicity_status'],'supported')
    elif t=='T041':found('CONFIRMATION_INCOMPLETE');found('ALBUMINURIA_PERSISTENCE_SUPPORTED',False)
    elif t=='T042':found('CONTEXT_UNCERTAIN_OR_CONFOUNDED');check('no chronicity support',c['chronicity_status']=='supported',False)
    elif t=='T043':found('EGFR_CHANGE_REVIEW',variant==2)
    elif t=='T044':found('EGFR_CHANGE_REVIEW');found('POST_THERAPY_DECLINE_REVIEW',variant==2)
    elif t=='T045':found('EGFR_CHANGE_REVIEW');found('MEDICATION_TIMING_UNKNOWN');found('POST_THERAPY_DECLINE_REVIEW',False)
    elif t=='T046':found('ACR_DOUBLING_REVIEW',variant==2)
    elif t in {'T047','T048'}:check('possible AKI',c['possible_aki']);criterion='SCR_ABSOLUTE' if t=='T047' else 'SCR_RELATIVE';check('acute criterion',any(criterion in f.get('detail',{}).get('criteria',[]) for f in c['findings']))
    elif t=='T049':check('strict urine output boundary',c['possible_aki'],variant==1)
    elif t=='T050':check('date-only acute timing',c['aki_evidence_status'],'timing_unresolved');check('no confirmed time-based trigger',c['possible_aki'],False)
    elif t=='T051':check('advanced referral reason','ADVANCED_GFR' in c['referral_review_reasons']);check('no urgent inference',c['urgent_review'],False)
    elif t=='T052':check('urgent review',c['urgent_review']);check('clinical review route','CLINICAL_REVIEW' in route);no_ml()
    elif t=='T053':check('persistent high ACR referral','PERSISTENT_HIGH_ACR' in c['referral_review_reasons'],variant==1);check('clinical review',c['clinical_review_needed'])
    elif t=='T054':check('albuminuria/hematuria referral','ALBUMINURIA_HEMATURIA' in c['referral_review_reasons'])
    elif t=='T055':found('NICE_ACCELERATED_REVIEW')
    elif t=='T056':found('NICE_ACCELERATED_REVIEW',False);found('EGFR_CHANGE_REVIEW')
    elif t=='T057':check('invalid raw evidence retained',bool(snap['review_tables']['lab_observations']));available(False,False);check('G/A unknown',[m['G'],m['A']],['G_UNKNOWN','A_UNKNOWN'])
    elif t=='T058':check('high ACR category',m['A'],'A3');check('clinical review',c['clinical_review_needed'])
    elif t=='T059':check('coarse test-only category',[m['G'],normal['monitoring']['G']],['G3a','G_UNKNOWN']);check('coarse evidence',g['recorded_evidence'][0]['kind'],'coarse_test_only');no_ml()
    elif t=='T060':check('no fabricated GFR',g['result_available'],False);check('GFR unknown',m['G'],'G_UNKNOWN');check('missing evidence route','TESTING_GAP_REVIEW' in route)
    elif t=='T061':check('mock ratio',[a['recorded_evidence'][0]['kind'],a['recorded_evidence'][0]['value'],m['A']],['mock_derived','30','A2']);check('ordinary ratio unavailable',normal['testing']['tests']['uACR']['result_available'],False)
    elif t=='T062':check('invalid ratio not derived',[a['result_available'],m['A'],a['result_reconciliation_needed']],[False,'A_UNKNOWN',True])
    elif t=='T063':check('no unit-induced AKI',c['possible_aki'],False);found('ACR_DOUBLING_REVIEW',False)
    elif t=='T064':check('distinct specimens retained',len({x['specimen_id'] for x in g['recorded_evidence']}),3);check('single valid date',e['prediction_eligibility']['valid_egfr_measurements'],1);check('history gate',e['history_status'],'insufficient_history')
    elif t=='T065':check('single accepted GFR evidence',len(g['recorded_evidence']),1);found('POSSIBLE_CKD')
    elif t=='T066':found('DISCORDANT_RESULTS');check('no exact GFR selected',g['result_available'],False)
    elif t=='T067':check('corrected G category',m['G'],'G3a' if pos==1 else 'G2');check('CKD evidence after correction',c['ckd_evidence_status'],'POSSIBLE_CKD' if pos==1 else 'NO_EVIDENCE_IN_AVAILABLE_RECORDS')
    elif t=='T068':check('future result provenance probe',t068_probe(state,oracle)['passed'])
    elif t=='T069':check('delayed result availability',a['result_available'],pos==2);check('order state',a['orders'][0]['state'],'result_pending' if pos==1 else 'fulfilled');check('specimen-anchored due date',am['due_date'],'2027-12-01')
    elif t=='T070':due(gm,'2026-12-22','due_today' if pos==1 else 'overdue');check('overdue route','OVERDUE_TEST_REVIEW' in route,pos>1)
    elif t=='T071':check('child scope',s['adult_status'],'child');check('no adult staging',[m['stable_routine_scope'],m['G']],[False,'G_UNKNOWN']);no_ml()
    elif t=='T072':check('adult boundary',s['adult_status'],'adult' if variant==1 else 'unknown');check('no endpoint assumption',e['endpoint_status'],'unknown');no_ml()
    elif t in {'T073','T074'}:check('special pathway',s['pathway'],'alternative_context_review');check('no stable adult staging',[m['stable_routine_scope'],m['G'],m['matrix_suggested_assessments_per_year']],[False,'G_UNKNOWN',None]);no_ml()
    elif t=='T075':check('inactive alternative care pathway',r['routes'],['ALTERNATIVE_CARE_PATHWAY']);check('care inactive reason','CARE_INACTIVE' in e['prediction_eligibility']['reason_codes']);no_ml()
    elif t=='T076':check('claim does not confirm CKD',c['ckd_evidence_status'],'POSSIBLE_CKD');found('CLAIM_DIAGNOSIS_UNVERIFIED')
    elif t=='T077':check('mock vs ordinary prior endpoint',[e['endpoint_status'],normal['eligibility']['endpoint_status']],['previous_event','unknown']);check('monitoring unchanged',m==normal['monitoring']);no_ml()
    elif t=='T078':check('endpoint unknown with candidate history',[e['endpoint_status'],e['history_status']],['unknown','candidate_history']);no_ml()
    elif t=='T079':check('missing required point',[e['history_status'],e['missing_relative_months']],['insufficient_history',[6]]);check('ACR independent',a['result_available']);no_ml()
    elif t=='T080':check('irregular history insufficient',[e['history_status'],e['missing_relative_months']],['insufficient_history',[6]]);no_ml()
    elif t=='T081':check('history and ACR gap',[e['history_status'],a['gap']],['candidate_history',True]);check('mock eligible route','ML_PREDICTION' in route);no_ml()
    elif t=='T082':check('function unavailable pending',e['prediction_eligibility']['status'],'pending');no_ml()
    elif t=='T083':check('explicit owner rejection','MOCK_UNSUPPORTED_BASELINE' in e['prediction_eligibility']['reason_codes']);check('not eligible',e['prediction_eligibility']['status'],'not_eligible');no_ml()
    elif t=='T084':check('authoritative GFR version 2',[(x['result_value'],snap['selected_events'][x['event_id']]['version_id']) for x in snap['tables']['lab_observations'] if x['code']=='SYN:EGFR'],[(78,'2')]);check('category remains G2',m['G'],'G2')
    elif t=='T085':check('new T2D indication',s['indicated_tests'],PAIR if pos==2 else []);check('specific ACR gap',a['gap'],pos==2);check('no GFR gap',g['gap'],False)
    elif t=='T086':check('order lifecycle ACR states',[a['gap'],a['pending_followup'],a['result_available']],[[True,False,False],[True,True,False],[False,False,True]][pos-1])
    elif t=='T087':found('CONTEXT_UNCERTAIN_OR_CONFOUNDED');check('no chronicity inference',c['chronicity_status'],'not_established')
    elif t=='T088':check('preliminary does not satisfy test',g['result_available'],False);check('critical review retained',c['urgent_review']);no_ml()
    elif t=='T089':check('both clinical calendar dates overdue',[gm['due_status'],am['due_status']],['overdue','overdue']);check('clinical dates',[gm['due_date'],am['due_date']],['2026-11-22']*2)
    elif t=='T090':check('cause referral','VERIFIED_CAUSE_UNCERTAIN' in c['referral_review_reasons']);found('EXTERNAL_RISK_THRESHOLD_UNRESOLVED');no_ml()
    else:raise ValueError('Missing scenario verification '+ref)
    return checks


def audit(acceptance, fixture_dir=None):
    p=paths(fixture_dir); cases=unique(read_json(p['manifest'])['assessments'],'expected_output_ref'); expectations=unique(read_json(p['expected'])['expected_results'],'expected_output_ref'); controls=read_json(p['harness'])['test_controls_only']; mocks=unique([x for x in controls if x['kind']=='ML_TEST_DOUBLE'],'expected_output_ref'); records=unique(acceptance['checkpoints'],'ref')
    if set(cases)!=set(expectations) or set(cases)!=set(records):raise ValueError('Incomplete coverage')
    wf=DetectionWorkflow(PatientDataLoader.from_json(p['input'],p['schema']),policy_path=p['policy'],ml_path=p['ml_policy'],output_schema=p['output_schema'])
    rows=[]
    for ref,case in sorted(cases.items()):
        oracle=expectations[ref];record=records[ref];s=trace(wf,case,mock_args(case,mocks.get(ref)));normal=trace(wf,case,{})
        result=s['result'];clinical=result['clinical_assessment'];pred=result['prediction_eligibility']
        if result['routes']!=record['actual_routes'] or pred['status']!=record['ml_actual'] or normal['result']['prediction_eligibility']['status']!=record['ordinary_actual']:raise ValueError('Acceptance mismatch '+ref)
        checks=scenario_checks(case,s,oracle,normal,p['policy'])
        if not checks:raise ValueError('No structured prose checks '+ref)
        rows.append({'ref':ref,'scenario':case['test_id'],'variant':case['variant_name'],'original_prose':oracle['clinical_assertions']+oracle['additional_assertions'],'checks':checks,'category_mismatches':record['category_mismatches'],'schema_limitations':oracle['schema_limitations'],'lifecycle_checks':record['lifecycle'],'clinical_signoff':'pending','partial_prose_verification':True,'observed':{'clinical':clinical,'routes':result['routes'],'screening':s['screening'],'testing':s['testing'],'monitoring':s['monitoring'],'clinical_node':s['clinical'],'eligibility':s['eligibility']}})
    return {'checkpoint_count':len(rows),'scenario_count':len({r['scenario'] for r in rows}),'structured_checks':sum(len(r['checks']) for r in rows),'structured_checks_pass':sum(c['pass'] for r in rows for c in r['checks']),'checkpoints_all_structured_checks_pass':sum(all(c['pass'] for c in r['checks']) for r in rows),'clinical_signoff_pending':len(rows),'rows':rows}


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--acceptance',type=Path,required=True);parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
    result=audit(read_json(args.acceptance));args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(result,indent=2)+'\n');print(json.dumps({k:v for k,v in result.items() if k!='rows'},indent=2))
    for row in result['rows']:
        for check in row['checks']:
            if not check['pass']:print(row['ref'],json.dumps(check))
    return 0 if result['structured_checks']==result['structured_checks_pass'] else 2

if __name__=='__main__':raise SystemExit(main())
