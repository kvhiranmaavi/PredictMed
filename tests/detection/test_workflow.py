"""End-to-end orchestration and local observation-state journal."""
import copy
import importlib.util
import unittest
from pathlib import Path
from test_routing import (ASSESSMENTS, DATA, SCHEMA, POLICY, ML_POLICY, OUTPUT_SCHEMA,
                          MOCK, RoutingHarness, compare_one)
from agents.detection.data_loader import PatientDataLoader
from agents.detection.workflow import DetectionWorkflow
from agents.detection.ml_eligibility import EligibilityAdapter, EndpointTestEvidence
from agents.detection.assessment_journal import AssessmentJournal

def controls(a):
    c=MOCK.get(a["expected_output_ref"])
    kw={"synthetic_test_mode":True}
    if c:
        kw["mock_endpoint"]=EndpointTestEvidence(a["patient_id"],a["as_of_at"],
            c["prior_target_event"],c["target_definition_version"],c.get("prior_target_event_at"))
        if c.get("function_result"):
            v=c["eligibility_function_version"];reply=c["function_result"]
            kw["adapter"]=EligibilityAdapter(v,lambda p:{**reply,"request_hash":p["request_hash"],
                "eligibility_function_version":v},"MOCK-RSF-v1",True)
    return kw

def invoke(wf,a,fixture=True):
    return wf.assess(a["patient_id"],a["as_of_at"],a["policy_profile"],**(controls(a) if fixture else {}))

class WorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        loader=PatientDataLoader.from_json(DATA,SCHEMA)
        cls.workflow=DetectionWorkflow(loader,policy_path=POLICY,ml_path=ML_POLICY,output_schema=OUTPUT_SCHEMA)
        cls.reference=RoutingHarness()
        cls.graph=None
        if importlib.util.find_spec("langgraph") is not None:
            cls.graph=DetectionWorkflow(loader,policy_path=POLICY,ml_path=ML_POLICY,output_schema=OUTPUT_SCHEMA,engine="langgraph")
    def cases(self,t): return [a for a in ASSESSMENTS if a["test_id"]==t]
    def test_ordinary_no_mock(self):
        for a in ASSESSMENTS:
            self.assertNotIn("ML_PREDICTION",invoke(self.workflow,a,False)["routes"])
    def test_test_controls_require_opt_in(self):
        a=self.cases("T081")[0]; kw=controls(a);kw["synthetic_test_mode"]=False
        with self.assertRaises(ValueError):self.workflow.assess(a["patient_id"],a["as_of_at"],a["policy_profile"],**kw)
    def test_invalid_engine(self):
        with self.assertRaises(ValueError):
            DetectionWorkflow(self.workflow.loader,policy_path=POLICY,ml_path=ML_POLICY,engine="invalid")
    def test_invalid_cutoff(self):
        a=self.cases("T001")[0]
        with self.assertRaises(ValueError):self.workflow.assess(a["patient_id"],"2026-12-23")
    def test_langgraph_all_checkpoints(self):
        if self.graph is None:self.skipTest("Install optional LangGraph dependency")
        for a in ASSESSMENTS:
            with self.subTest(ref=a["expected_output_ref"]):
                self.assertEqual(invoke(self.graph,a),invoke(self.workflow,a))
    def test_journal_replay_and_instance_isolation(self):
        r=invoke(self.workflow,self.cases("T003")[0],False)
        j=AssessmentJournal(output_schema=OUTPUT_SCHEMA)
        self.assertEqual(j.record(r)["disposition"],"current")
        self.assertEqual(j.record(r)["disposition"],"replay")
        self.assertEqual(len(j.snapshot()["assessments"]),1)
        self.assertEqual(AssessmentJournal(output_schema=OUTPUT_SCHEMA).record(r)["disposition"],"current")

    def test_journal_later_and_historical(self):
        results=[invoke(self.workflow,a,False) for a in self.cases("T086")]
        j=AssessmentJournal(output_schema=OUTPUT_SCHEMA)
        self.assertEqual(j.record(results[1])["disposition"],"current")
        self.assertEqual(j.record(results[0])["disposition"],"historical")
        change=j.record(results[2]);self.assertEqual(change["disposition"],"current")
        self.assertIn("not_observed_review",{x["transition"] for x in change["transitions"]})
        self.assertEqual(j.record(results[1])["disposition"],"replay")
        self.assertEqual(j.snapshot()["current"][0]["assessment_id"],results[2]["assessment_id"])

    def test_same_cutoff_conflict(self):
        r=invoke(self.workflow,self.cases("T003")[0],False)
        j=AssessmentJournal(output_schema=OUTPUT_SCHEMA)
        j.record(r)
        other=copy.deepcopy(r);other["assessment_id"]=r["assessment_id"][:-1]+("0" if r["assessment_id"][-1]!="0" else "1")
        self.assertEqual(j.record(other)["disposition"],"same_cutoff_conflict")
        self.assertEqual(j.snapshot()["current"][0]["assessment_id"],r["assessment_id"])

    def test_same_id_different_content(self):
        r=invoke(self.workflow,self.cases("T003")[0],False)
        j=AssessmentJournal(output_schema=OUTPUT_SCHEMA)
        j.record(r);other=copy.deepcopy(r);other["snapshot_hash"]="0"*64
        if other["snapshot_hash"]==r["snapshot_hash"]:other["snapshot_hash"]="1"*64
        with self.assertRaises(ValueError):j.record(other)

def checkpoint(a):
    def test(self):
        actual=invoke(self.workflow,a)
        self.assertEqual(actual,self.reference.evaluate(a))
        row=compare_one(a,actual)
        self.assertFalse(row["missing_routes"] or row["forbidden_routes_present"] or row["unexpected_exact_routes"],row)
    return test
for a in ASSESSMENTS:
    setattr(WorkflowTests,"test_checkpoint_"+a["expected_output_ref"].replace("-","_"),checkpoint(a))
