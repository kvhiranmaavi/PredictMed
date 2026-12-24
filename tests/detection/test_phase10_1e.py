"""Regression tests for verified attribution gaps and T068 evidence roles."""
from copy import deepcopy
import unittest
from agents.detection.data_loader import read_json,PatientDataLoader
from agents.detection.workflow import DetectionWorkflow
from audit_ml_discrepancies import trace
from audit_rule_mapping import t068_probe
from validate_detection_acceptance import paths,unique


class RuleMappingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        p=paths();cls.p=p;cls.doc=read_json(p['input']);cls.wf=DetectionWorkflow(PatientDataLoader(cls.doc,read_json(p['schema'])))
        cls.cases=unique(read_json(p['manifest'])['assessments'],'expected_output_ref')
        cls.oracle=unique(read_json(p['expected'])['expected_results'],'expected_output_ref')

    def state(self,ref,mock=True):
        return trace(self.wf,self.cases[ref],{'synthetic_test_mode':mock})

    def test_claim_result_unavailable_attribution(self):
        s=self.state('T014-V01-C01');t=s['testing']['tests']['eGFR']
        self.assertFalse(t['result_available']);self.assertEqual(t['history_status'],'COMPLETED_RESULT_UNAVAILABLE')
        f=[f for f in s['result']['clinical_assessment']['findings'] if f['status']=='CLAIM_RESULT_UNAVAILABLE']
        self.assertEqual(len(f),1);self.assertEqual(f[0]['rule_id'],'DET-ORD-002');self.assertEqual(f[0]['evidence_refs'],t['claim_event_ids'])
        self.assertNotIn('ML_PREDICTION',s['result']['routes'])

    def test_mock_derivation_explicitly_isolated(self):
        ref='T061-V01-C01';s=self.state(ref);t=s['testing']['tests']['uACR']['recorded_evidence'][0]
        self.assertEqual(t['kind'],'mock_derived');self.assertEqual(t['value'],'30')
        f=[f for f in s['result']['clinical_assessment']['findings'] if f['status']=='MOCK_DERIVED_ACR_TEST_ONLY']
        self.assertEqual(len(f),1);self.assertEqual(f[0]['rule_id'],'DET-DQ-005');self.assertEqual(f[0]['evidence_refs'],t['event_ids'])
        ordinary=self.state(ref,False)
        self.assertFalse(ordinary['testing']['tests']['uACR']['result_available'])
        self.assertNotIn('MOCK_DERIVED_ACR_TEST_ONLY',{f['status'] for f in ordinary['result']['clinical_assessment']['findings']})

    def test_due_boundaries_are_visible_without_overdue_route(self):
        for ref,expected in [('T020-V01-C01','APPROACHING_DUE'),('T020-V01-C02','DUE_TODAY'),('T020-V01-C03','OVERDUE')]:
            with self.subTest(ref=ref):
                s=self.state(ref);self.assertIn(expected,{f['status'] for f in s['result']['clinical_assessment']['findings'] if f['rule_id']=='DET-MON-005'})
                self.assertEqual('OVERDUE_TEST_REVIEW' in s['result']['routes'],expected=='OVERDUE')
        s=self.state('T021-V02-C01');self.assertNotIn('DET-MON-005',{f['rule_id'] for f in s['result']['clinical_assessment']['findings']})

    def test_future_result_only_quality_evidence(self):
        ref='T068-V01-C01';s=self.state(ref);probe=t068_probe(s,self.oracle[ref]);self.assertTrue(probe['passed'])
        self.assertEqual(probe['literal_extra_refs'],['SYN-P00135-E-020'])

    def test_future_result_clinical_leak_fails_probe(self):
        ref='T068-V01-C01';s=deepcopy(self.state(ref));s['result']['clinical_assessment']['findings'].append({'rule_id':'DET-CKD-002','status':'A1','evidence_refs':['SYN-P00135-E-020']})
        self.assertFalse(t068_probe(s,self.oracle[ref])['passed'])

    def test_future_result_value_changes_no_clinical_decision(self):
        ref='T068-V01-C01';before=self.state(ref);doc=deepcopy(self.doc)
        row=next(r for r in doc['tables']['lab_observations'] if r['event_id']=='SYN-P00135-E-020');row['result_value']=900
        wf=DetectionWorkflow(PatientDataLoader(doc,read_json(self.p['schema'])))
        after=trace(wf,self.cases[ref],{'synthetic_test_mode':True})
        for k in ['clinical_assessment','prediction_eligibility','routes']:
            self.assertEqual(before['result'][k],after['result'][k])
        self.assertTrue(t068_probe(after,self.oracle[ref])['passed'])
