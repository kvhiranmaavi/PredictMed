"""Backend interface contracts, synthetic guards, replay and event-trigger tests."""
import copy
import importlib.util
import unittest
from pathlib import Path
from test_routing import ASSESSMENTS, DATA, SCHEMA, POLICY, ML_POLICY, OUTPUT_SCHEMA
from agents.detection.data_loader import read_json, PatientDataLoader
from agents.detection.integration import DetectionService, IntegrationError, INTERFACE_VERSION, synthetic_patient_bundle
from agents.detection.workflow import DetectionWorkflow
from agents.detection.snapshot_builder import timestamp

ROOT=Path(__file__).resolve().parents[2]
class IntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc=read_json(DATA); cls.policies=read_json(POLICY)
        cls.kw=dict(input_schema=SCHEMA,output_schema=OUTPUT_SCHEMA,policy_path=POLICY,ml_path=ML_POLICY,
                    request_schema=ROOT/"schemas"/"detection_request.schema.json",
                    response_schema=ROOT/"schemas"/"detection_integration_response.schema.json")
        cls.default=DetectionService(**cls.kw)
        cls.service=DetectionService(**cls.kw,allowed_profiles=cls.policies["policies"])
        cls.workflow=DetectionWorkflow(PatientDataLoader.from_json(DATA,SCHEMA),policy_path=POLICY,
                                       ml_path=ML_POLICY,output_schema=OUTPUT_SCHEMA)
        cls.base=next(a for a in ASSESSMENTS if a["test_id"]=="T001")
    def request(self,a=None,trigger="manual"):
        a=a or self.base
        return dict(interface_version=INTERFACE_VERSION,request_id="req-"+a["expected_output_ref"],
                    patient_id=a["patient_id"],as_of_at=a["as_of_at"],trigger=trigger,
                    policy_profile=a["policy_profile"],patient_bundle=synthetic_patient_bundle(self.doc,a["patient_id"]))
    def reject(self,r,code,service=None):
        with self.assertRaises(IntegrationError) as c:(service or self.service).assess(r)
        self.assertEqual(c.exception.code,code)
    def test_default_profile(self):
        r=self.request();r.pop("policy_profile");self.assertEqual(self.default.assess(r)["assessment"]["policy_profile"],self.policies["default_profile"])
    def test_wrong_interface_version(self):
        r=self.request();r["interface_version"]="unknown";self.reject(r,"INVALID_REQUEST")
    def test_non_synthetic_bundle(self):
        r=self.request();r["patient_bundle"]["data_origin"]="real";self.reject(r,"SYNTHETIC_ONLY")
    def test_non_synthetic_patient_id(self):
        r=self.request();r["patient_id"]="REAL-123";self.reject(r,"INVALID_REQUEST")
    def test_nonfinite_json(self):
        r=self.request();r["patient_bundle"]["extra"]=float("nan");self.reject(r,"INVALID_REQUEST")
    def test_mock_controls_not_accepted(self):
        for key in ("mock_endpoint","synthetic_test_mode","adapter","expected_results"):
            r=self.request();r[key]=True;self.reject(r,"INVALID_REQUEST")
    def test_wrong_patient(self):
        r=self.request();r["patient_id"]="SYN-OTHER";self.reject(r,"PATIENT_SCOPE_MISMATCH")
    def test_multiple_patients(self):
        r=self.request();r["patient_bundle"]=copy.deepcopy(self.doc);self.reject(r,"PATIENT_SCOPE_MISMATCH")
    def test_cross_patient_payload(self):
        r=self.request();r["patient_bundle"]["tables"]["lab_observations"][0]["patient_id"]="SYN-OTHER";self.reject(r,"INVALID_BUNDLE")
    def test_duplicate_canonical_event(self):
        r=self.request();rows=r["patient_bundle"]["tables"]["events"];rows.append(copy.deepcopy(rows[0]));self.reject(r,"INVALID_BUNDLE")
    def test_unapproved_profile(self):
        r=self.request();r["policy_profile"]="UNKNOWN";self.reject(r,"PROFILE_NOT_ALLOWED")
    def test_restricted_profile(self):
        r=self.request();r["policy_profile"]=next(k for k in self.policies["policies"] if k!=self.policies["default_profile"]);self.reject(r,"PROFILE_NOT_ALLOWED",self.default)
    def test_bad_cutoff(self):
        r=self.request();r["as_of_at"]="2026-12-22T23:59:59";self.reject(r,"INVALID_REQUEST")
    def test_missing_trigger(self):
        r=self.request(trigger="record_changed");self.reject(r,"INVALID_REQUEST")
    def test_unexpected_trigger(self):
        r=self.request();r["trigger_event_id"]="SYN-E";self.reject(r,"INVALID_REQUEST")
    def test_absent_event(self):
        r=self.request(trigger="record_changed");r["trigger_event_id"]="SYN-NOT-FOUND";self.reject(r,"TRIGGER_NOT_VISIBLE")
    def test_future_event(self):
        a=next(a for a in ASSESSMENTS if a["test_id"]=="T069" and a["checkpoint_order"]==1)
        r=self.request(a,"record_changed");r["trigger_event_id"]=next(e["event_id"] for e in r["patient_bundle"]["tables"]["events"] if timestamp(e["available_at"])>timestamp(a["as_of_at"]));self.reject(r,"TRIGGER_NOT_VISIBLE")
    def test_replay_correlation_independent(self):
        r=self.request();a=self.service.assess(r);r["request_id"]="retry-001";b=self.service.assess(r)
        self.assertEqual(a["assessment"],b["assessment"]);self.assertNotEqual(a["request_id"],b["request_id"])
    def test_event_change(self):
        a,b=[a for a in ASSESSMENTS if a["test_id"]=="T069"]
        initial=self.request(a)
        # Simulate first DB read before new result was received; retain all visible version history.
        tables=initial["patient_bundle"]["tables"]
        latest_ids={e["event_id"] for e in tables["events"] if timestamp(e["received_at"])>timestamp(a["as_of_at"]) or timestamp(e["available_at"])>timestamp(a["as_of_at"])}
        for name in tables:
            if name!="patients":tables[name]=[r for r in tables[name] if r["event_id"] not in latest_ids]
        first=self.service.assess(initial)["assessment"]
        r=self.request(b,"record_changed");r["trigger_event_id"]=next(e["event_id"] for e in r["patient_bundle"]["tables"]["events"] if e["event_type"]=="lab_observations" and e["event_id"] in latest_ids and timestamp(e["available_at"])<=timestamp(b["as_of_at"]))
        second=self.service.assess(r)["assessment"]
        self.assertIn("PENDING_TEST_FOLLOWUP",first["routes"]);self.assertNotIn("PENDING_TEST_FOLLOWUP",second["routes"]);self.assertNotIn("TESTING_GAP_REVIEW",second["routes"])
    def test_timer_reassessment(self):
        a,b,_=[a for a in ASSESSMENTS if a["test_id"]=="T070"];first=self.service.assess(self.request(a))["assessment"]
        self.assertIsNotNone(first["next_reassessment_at"]);r=self.request(b,"scheduled_reassessment");r["as_of_at"]=first["next_reassessment_at"]
        second=self.service.assess(r)["assessment"];self.assertIn("OVERDUE_TEST_REVIEW",second["routes"])
    def test_no_mutation(self):
        r=self.request();old=copy.deepcopy(r);self.service.assess(r);self.assertEqual(r,old)
    def test_mock_eligible_checkpoint_cannot_dispatch(self):
        a=next(a for a in ASSESSMENTS if a["test_id"]=="T081");r=self.service.assess(self.request(a))
        self.assertFalse(r["prediction_dispatch_allowed"]);self.assertNotIn("ML_PREDICTION",r["assessment"]["routes"])
    def test_langgraph_integration_parity(self):
        if importlib.util.find_spec("langgraph") is None:self.skipTest("Install Phase 8 LangGraph dependency")
        g=DetectionService(**self.kw,allowed_profiles=self.policies["policies"],engine="langgraph")
        for a in ASSESSMENTS:
            with self.subTest(ref=a["expected_output_ref"]):
                request=self.request(a);self.assertEqual(g.assess(request)["assessment"],self.service.assess(request)["assessment"])

def check(a):
    def test(self):
        r=self.service.assess(self.request(a));expected=self.workflow.assess(a["patient_id"],a["as_of_at"],a["policy_profile"])
        self.assertEqual(r["assessment"],expected);self.assertFalse(r["prediction_dispatch_allowed"]);self.assertTrue(r["research_only"])
    return test
for a in ASSESSMENTS:setattr(IntegrationTests,"test_checkpoint_"+a["expected_output_ref"].replace("-","_"),check(a))
