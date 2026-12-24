"""Structural preflight only; no clinical rules or fixture generation."""
import json, sys
from pathlib import Path
from datetime import datetime
from collections import Counter
from jsonschema import Draft202012Validator, FormatChecker

KEYS = {'patients':'patient_id','events':'event_id','enrollments':'enrollment_id','coverage':'coverage_id','claims':'claim_id','conditions':'condition_id','risk_facts':'risk_id','assessment_markers':'marker_id','clinical_contexts':'context_id','lab_observations':'observation_id','medications':'medication_id','test_orders':'order_id','care_plans':'plan_id','access_factors':'access_id','clinical_observations':'observation_id','ml_contexts':'event_id'}

def validate(data):
    schema_path = Path(__file__).resolve().parents[2] / 'schemas' / 'patient_dataset.schema.json'
    schema = json.loads(schema_path.read_text())
    errors = [f"schema {list(e.absolute_path)}: {e.message}" for e in Draft202012Validator(schema, format_checker=FormatChecker()).iter_errors(data)]
    if errors:
        return errors
    t = data['tables']
    for name, key in KEYS.items():
        rows = t[name]
        ids = [(r[key], r.get('event_id')) if name not in ('patients','events') else r[key] for r in rows]
        for item,c in Counter(ids).items():
            if c > 1: errors.append(f'{name}: duplicate key {item}')
    patient_ids = {r['patient_id'] for r in t['patients']}
    events = {r['event_id']:r for r in t['events']}
    for e in t['events']:
        if e['patient_id'] not in patient_ids: errors.append(f"event {e['event_id']}: unknown patient")
        received = datetime.fromisoformat(e['received_at'].replace('Z','+00:00'))
        available = datetime.fromisoformat(e['available_at'].replace('Z','+00:00'))
        if available < received: errors.append(f"event {e['event_id']}: available before received")
        if e.get('supersedes_id') and e['supersedes_id'] not in events: errors.append(f"event {e['event_id']}: missing superseded event")
    for table, rows in t.items():
        if table in ('patients','events'): continue
        for r in rows:
            if r['patient_id'] not in patient_ids: errors.append(f'{table}: unknown patient {r["patient_id"]}')
            e=events.get(r['event_id'])
            if e is None or e['patient_id']!=r['patient_id']: errors.append(f'{table}: missing or cross-patient event {r["event_id"]}')
    return errors

if __name__=='__main__':
    issues=validate(json.loads(Path(sys.argv[1]).read_text()))
    print(json.dumps({'structural_issue_count':len(issues),'issues':issues,'clinical_validation_performed':False},indent=2))
    sys.exit(bool(issues))
