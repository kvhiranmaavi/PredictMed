"""ML eligibility contract checks: real policy fail-closed, mock tests isolated."""
import copy
import os
from dataclasses import replace
from pathlib import Path
import unittest
from jsonschema import Draft202012Validator

from agents.detection.data_loader import PatientDataLoader,read_json
from agents.detection.snapshot_builder import SnapshotBuilder
from agents.detection.screening import evaluate_screening,load_screening_policy
from agents.detection.testing_assessment import evaluate_testing,load_testing_policy
from agents.detection.monitoring import evaluate_monitoring,load_monitoring_policy
from agents.detection.clinical_review import evaluate_clinical_review,load_clinical_policy
from agents.detection.ml_eligibility import evaluate_ml_eligibility,load_ml_policy,EligibilityAdapter,EndpointTestEvidence,canonical_hash

ROOT=Path(__file__).resolve().parents[2]
OVERRIDE=os.getenv("PREDICTMED_STAGE_A_DIR")
def path(filename,relative):return Path(OVERRIDE)/filename if OVERRIDE else ROOT/relative/filename
DATA=path("PredictMed_Functional_Input.json","data/functional")
SCHEMA=path("patient_dataset.schema.json","schemas")
MANIFEST=path("Scenario_Manifest.json","data/test_fixtures")
POLICY=path("Policy_Profiles.json","config")
ML_POLICY=path("ml_policy.json","config")
HARNESS=path("Test_Harness.json","data/test_fixtures")
OUTPUT_SCHEMA=path("detection_output.schema.json","schemas")
ASSESSMENTS=read_json(MANIFEST)["assessments"]
MOCK={r["expected_output_ref"]:r for r in read_json(HARNESS)["test_controls_only"] if r["kind"]=="ML_TEST_DOUBLE"}

class MLEligibilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.builder=SnapshotBuilder(PatientDataLoader.from_json(DATA,SCHEMA))
        cls.policy=load_ml_policy(ML_POLICY)
        cls.validator=Draft202012Validator(read_json(OUTPUT_SCHEMA)["properties"]["prediction_eligibility"])
    def inputs(self,a):
        s=self.builder.build(a["patient_id"],a["as_of_at"]);n=a["policy_profile"]
        sc=evaluate_screening(s,load_screening_policy(n,POLICY))
        ts=evaluate_testing(s,sc,load_testing_policy(n,POLICY),synthetic_test_mode=True)
        mon=evaluate_monitoring(s,sc,ts,load_monitoring_policy(n,POLICY))
        cl=evaluate_clinical_review(s,sc,ts,mon,load_clinical_policy(n,POLICY))
        return s,sc,mon,cl,self.policy
    def cases(self,t):return [a for a in ASSESSMENTS if a["test_id"]==t]
    def result(self,t):return [evaluate_ml_eligibility(*self.inputs(a)) for a in self.cases(t)]
    def control(self,a):
        c=MOCK[a["expected_output_ref"]]
        endpoint=EndpointTestEvidence(a["patient_id"],a["as_of_at"],c["prior_target_event"],c["target_definition_version"],c.get("prior_target_event_at"))
        reply=c.get("function_result")
        adapter=None
        if reply:
            version=c["eligibility_function_version"]
            def mock(request):
                return {**reply,"request_hash":request["request_hash"],"eligibility_function_version":version}
            adapter=EligibilityAdapter(version,mock,"MOCK-RSF-v1",True)
        return {"synthetic_test_mode":True,"mock_endpoint":endpoint,"adapter":adapter}
    def mock_result(self,t):
        a=self.cases(t)[0];return evaluate_ml_eligibility(*self.inputs(a),**self.control(a))
    def test_draft_contract_pending(self):
        self.assertFalse(self.policy.real_contract_ready)
        self.assertIsNone(self.policy.feature_manifest);self.assertIsNone(self.policy.target_version)
    def test_healthy_ineligible(self):
        self.assertEqual(self.result("T001")[0]["prediction_eligibility"]["status"],"not_eligible")
    def test_unknown_ckd_unresolved(self):
        self.assertEqual(self.result("T002")[0]["prediction_eligibility"]["status"],"unresolved")
    def test_same_day_distinct_not_three_months(self):
        r=self.result("T064")[0];self.assertEqual(r["prediction_eligibility"]["valid_egfr_measurements"],1)
        self.assertEqual(r["history_status"],"insufficient_history")
    def test_age_boundary(self):
        self.assertEqual(self.result("T071")[0]["prediction_eligibility"]["status"],"not_eligible")
        a,b=self.result("T072");self.assertEqual(a["history_status"],"candidate_history")
        self.assertEqual(b["prediction_eligibility"]["status"],"unresolved")
    def test_special_context_hold(self):
        for x in self.result("T073")+self.result("T074"):self.assertEqual(x["prediction_eligibility"]["status"],"safety_hold")
    def test_inactive(self):
        for x in self.result("T075"):self.assertEqual(x["prediction_eligibility"]["status"],"not_eligible")
    def test_claim_only(self):
        self.assertEqual(self.result("T076")[0]["prediction_eligibility"]["status"],"unresolved")
    def test_endpoint_harness_not_runtime(self):
        self.assertEqual(self.result("T077")[0]["endpoint_status"],"unknown")
        r=self.mock_result("T077");self.assertEqual(r["prediction_eligibility"]["status"],"not_eligible")
        self.assertIn("PRIOR_TARGET_EVENT",r["prediction_eligibility"]["reason_codes"])
    def test_endpoint_unknown(self):
        r=self.result("T078")[0];self.assertEqual(r["history_status"],"candidate_history");self.assertEqual(r["prediction_eligibility"]["status"],"unresolved")
    def test_two_measurements(self):
        r=self.mock_result("T079");self.assertEqual(r["prediction_eligibility"]["status"],"insufficient_history");self.assertEqual(r["missing_relative_months"],[6])
    def test_irregular_points_not_accepted(self):
        r=self.result("T080")[0];self.assertEqual(r["prediction_eligibility"]["valid_egfr_measurements"],4)
        self.assertEqual(r["missing_relative_months"],[6]);self.assertEqual(r["history_status"],"insufficient_history")
    def test_mock_candidate_only_eligible(self):
        r=self.mock_result("T081")
        self.assertEqual(r["prediction_eligibility"]["status"],"eligible")
        self.assertTrue(r["mock_prediction_route_allowed"]);self.assertFalse(r["prediction_authorized"])
        self.assertEqual([p["required_date"] for p in r["required_points"]],["2025-12-22","2026-06-22","2026-12-22"])
    def test_unavailable_function(self):
        r=self.mock_result("T082");self.assertEqual(r["prediction_eligibility"]["status"],"pending")
    def test_owner_rejection_mock(self):
        r=self.mock_result("T083");self.assertEqual(r["prediction_eligibility"]["status"],"not_eligible")
        self.assertIn("MOCK_UNSUPPORTED_BASELINE",r["prediction_eligibility"]["reason_codes"])
    def test_acute_hold(self):
        for t in ("T047","T048","T052","T088"):
            self.assertTrue(all(r["prediction_eligibility"]["status"]=="safety_hold" for r in self.result(t)))
    def test_mock_rejected_outside_test_mode(self):
        a=self.cases("T081")[0];kw=self.control(a);kw["synthetic_test_mode"]=False
        with self.assertRaises(ValueError):evaluate_ml_eligibility(*self.inputs(a),**kw)
    def test_unmatched_mock_endpoint_rejected(self):
        a=self.cases("T081")[0];kw=self.control(a);kw["mock_endpoint"]=replace(kw["mock_endpoint"],patient_id="SYN-other")
        with self.assertRaises(ValueError):evaluate_ml_eligibility(*self.inputs(a),**kw)
    def test_unapproved_contract_does_not_call_real_adapter(self):
        a=self.cases("T081")[0];args=list(self.inputs(a))
        args[0]["tables"]["ml_contexts"][0].update({"prior_target_event":False,"target_definition_version":"test-target"})
        args[-1]=replace(self.policy,target_version="test-target")
        calls=[]
        adapter=EligibilityAdapter("test-version",lambda p:calls.append(p),"test-model")
        r=evaluate_ml_eligibility(*args,adapter=adapter);self.assertEqual(r["prediction_eligibility"]["status"],"pending")
        self.assertFalse(calls);self.assertFalse(r["prediction_authorized"])
    def test_missing_optional_fields_do_not_block_mock(self):
        a=self.cases("T081")[0];s,sc,m,cl,p=self.inputs(a)
        s["tables"]["lab_observations"]=[r for r in s["tables"]["lab_observations"] if r["code"]=="SYN:EGFR"]
        s["tables"]["medications"]=[]
        r=evaluate_ml_eligibility(s,sc,m,cl,p,**self.control(a));self.assertEqual(r["prediction_eligibility"]["status"],"eligible")
    def test_failed_function_pending(self):
        a=self.cases("T081")[0];kw=self.control(a)
        def fail(p):raise RuntimeError("injected failure")
        kw["adapter"]=replace(kw["adapter"],function=fail)
        r=evaluate_ml_eligibility(*self.inputs(a),**kw);self.assertEqual(r["prediction_eligibility"]["status"],"pending")
    def test_stale_hash_response_rejected(self):
        a=self.cases("T081")[0];kw=self.control(a)
        kw["adapter"]=replace(kw["adapter"],function=lambda p:{"request_hash":"stale","status":"eligible","reason":"x","eligibility_function_version":p["eligibility_function_version"]})
        r=evaluate_ml_eligibility(*self.inputs(a),**kw);self.assertEqual(r["prediction_eligibility"]["status"],"pending")
    def test_response_wrong_version_rejected(self):
        a=self.cases("T081")[0];kw=self.control(a)
        kw["adapter"]=replace(kw["adapter"],function=lambda p:{"request_hash":p["request_hash"],"status":"eligible","reason":"x","eligibility_function_version":"wrong"})
        r=evaluate_ml_eligibility(*self.inputs(a),**kw);self.assertEqual(r["prediction_eligibility"]["status"],"pending")
    def test_payload_hash_no_audit_or_review_tables(self):
        a=self.cases("T081")[0];args=self.inputs(a);kw=self.control(a);calls=[]
        def capture(p):
            h=p.pop("request_hash");self.assertEqual(canonical_hash(p),h)
            self.assertNotIn("audit",p);self.assertNotIn("review_tables",p);self.assertNotIn("expected_output_ref",p)
            self.assertTrue(p["mock_only"]);calls.append(h)
            return {"request_hash":h,"status":"eligible","reason":"MOCK_TEST","eligibility_function_version":p["eligibility_function_version"]}
        original=copy.deepcopy(args);kw["adapter"]=replace(kw["adapter"],function=capture)
        r=evaluate_ml_eligibility(*args,**kw);self.assertEqual(r["prediction_eligibility"]["status"],"eligible")
        self.assertEqual(args,original);self.assertEqual(len(calls),1)
    def test_ambiguous_specimen_date_unresolved(self):
        a=self.cases("T081")[0];args=self.inputs(a);s=args[0]
        row=copy.deepcopy(next(r for r in s["tables"]["lab_observations"] if r["code"]=="SYN:EGFR"))
        old=row["event_id"];row["event_id"]="extra-specimen";row["specimen_id"]="extra-specimen"
        s["tables"]["lab_observations"].append(row);s["selected_events"][row["event_id"]]=copy.deepcopy(s["selected_events"][old]);s["observation_states"][row["event_id"]]="accepted"
        r=evaluate_ml_eligibility(*args,**self.control(a));self.assertEqual(r["prediction_eligibility"]["status"],"unresolved")
        self.assertTrue(r["ambiguous_relative_months"])
    def test_safety_hold_overrides_mock(self):
        a=self.cases("T081")[0];args=self.inputs(a);args[3]["urgent_review"]=True
        r=evaluate_ml_eligibility(*args,**self.control(a));self.assertEqual(r["prediction_eligibility"]["status"],"safety_hold")
        self.assertFalse(r["mock_prediction_route_allowed"])

def checkpoint(a):
    def test(self):
        args=self.inputs(a);r=evaluate_ml_eligibility(*args)
        self.validator.validate(r["prediction_eligibility"])
        self.assertFalse(r["clinical_approval"]);self.assertFalse(r["prediction_authorized"])
        self.assertFalse(r["mock_prediction_route_allowed"]);self.assertNotEqual(r["prediction_eligibility"]["status"],"eligible")
        self.assertEqual([p["relative_month"] for p in r["required_points"]],[0,6,12])
        visible=set(args[0]["selected_events"])|set(args[0]["review_events"])
        for f in r["findings"]:self.assertTrue(set(f["event_ids"])<=visible)
    return test
for a in ASSESSMENTS:setattr(MLEligibilityTests,"test_checkpoint_"+a["expected_output_ref"].replace("-","_"),checkpoint(a))
