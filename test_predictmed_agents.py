import unittest,json
from pathlib import Path
from predictmed_agents.__main__ import read,run
from predictmed_agents.clinical import clinical_reasoning
from predictmed_agents.care import prioritize
D=Path(__file__).resolve().parent/'demo'
DATE='2026-01-01'
class Tests(unittest.TestCase):
    def setUp(self):
        self.s=read(D/'research_scores.csv')[1]
        self.t=[x for x in read(D/'timeline.csv') if x['member_key']=='B001']
        self.e=json.loads((D/'evidence.json').read_text())['B001']
    def case(self): return clinical_reasoning(self.s,self.t,self.e)
    def queue(self,cases,minutes=20):
        return prioritize(cases,read(D/'patients.csv'),read(D/'capacity.csv'),DATE,minutes)
    def test_batch(self):
        q=run(D,D/'patients.csv',D/'capacity.csv',DATE,20,D/'evidence.json')['queue']
        self.assertEqual([len(q[k]) for k in ('proposed','overflow','data_review')],[6,5,1])
        self.assertEqual(q['unallocated_alerts'],['B000'])
    def test_signed(self): self.assertEqual(self.case()['drivers'][-1]['contribution_pp'],-1)
    def test_bad_shap(self):
        self.e['shap']['reference_probability']=.8
        self.assertFalse(self.case()['drivers'])
    def test_missing(self):
        self.t.pop()
        self.assertIsNone(self.case()['risk_12m'])
    def test_cutoff(self):
        self.t.append(dict(self.t[0],date='2026-02-01'))
        self.assertEqual(len(self.case()['observations']),3)
    def test_alert_first(self):
        a=self.case()
        b=dict(a,member_key='B004',risk_12m=None,route='clinical_review',alerts=['review'])
        q=self.queue([a,b],60)
        self.assertEqual(q['proposed'][0]['member_key'],'B004')
    def test_no_duplicates(self):
        with self.assertRaises(ValueError): self.queue([self.case()]*2)
    def test_source(self):
        self.e['synthetic_only']=False
        with self.assertRaises(ValueError): self.case()
    def test_wrong_member(self):
        self.e['member_key']='B999'
        with self.assertRaises(ValueError): self.case()
    def test_nonfinite(self):
        self.s['risk_12m']='nan'
        with self.assertRaises(ValueError): self.case()
    def test_simulated_pattern(self):
        self.e.update(medication_pattern='continued_decline',independent_review=True)
        self.assertEqual(self.case()['route'],'clinical_review')
    def test_unassigned(self):
        self.assertEqual(len(self.queue([dict(self.case(),member_key='X')])['unassigned']),1)
