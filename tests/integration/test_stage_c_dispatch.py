import copy
import unittest
from agents.stage_c_dispatch import research_decision
from agents.detection.data_loader import read_json
from agents.stage_c_dispatch import CONTRACT


class StageCDispatchTests(unittest.TestCase):
    def setUp(self):
        self.contract=read_json(CONTRACT)
        self.result={"research_only":True,"prediction_dispatch_allowed":False,
           "assessment":{"patient_id":"SYN-C-0001","prediction_eligibility":{"status":"unresolved",
               "reason_codes":["OBSERVATION_COMPATIBILITY_UNRESOLVED","PRIOR_TARGET_EVENT_UNKNOWN"]},
               "routes":["CLINICAL_REVIEW","DATA_QUALITY_REVIEW"],"human_review_required":True,
               "clinical_assessment":{"acute_review_status":"not_established_in_available_records",
               "ckd_status":"DOCUMENTED_CONFIRMED_CKD","findings":[dict(rule_id="DET-REV-006",status="REFERRAL_ADVANCED_GFR")]}}}
        self.snapshot={"patient_id":"SYN-C-0001","patient":{"deceased_status":False},"tables":{
            "clinical_contexts":[dict(gfr_stability="stable",akd_aki_status="not_known",dialysis_status="not_receiving",
                 transplant_status="not_recipient",pregnancy_status=False,factor_status=False,urgent_flag=False)],
            "ml_contexts":[dict(prior_target_event=False,target_definition_version=self.contract["fixture_endpoint_version"])],
            "test_orders":[],"medications":[]}}
        self.layer1={"eligibility":"schedule_ready","baseline_check":"passed"}

    def call(self):
        return research_decision(self.result,self.snapshot,self.layer1,self.contract)

    def test_chronic_review_preserved_research_only(self):
        before=copy.deepcopy(self.result)
        d=self.call()
        self.assertEqual(d["status"],"research_dispatch_ready")
        self.assertTrue(d["clinical_review_retained"])
        self.assertFalse(d["clinical_dispatch_authorized"])
        self.assertEqual(before,self.result)

    def test_clinical_authorization_rejected(self):
        self.result["prediction_dispatch_allowed"]=True
        with self.assertRaises(ValueError):self.call()

    def test_layer1_and_baseline_blocks(self):
        for status in ("clinical_review","outside_scope","insufficient_or_irregular_schedule","data_review"):
            with self.subTest(status=status):
                self.layer1["eligibility"]=status
                self.assertEqual(self.call()["status"],"withheld")
        self.layer1.update(eligibility="schedule_ready",baseline_check="failed")
        self.assertEqual(self.call()["status"],"withheld")

    def test_prior_event_or_unknown_blocks(self):
        for state in (None,True):
            with self.subTest(state=state):
                self.snapshot["tables"]["ml_contexts"][0]["prior_target_event"]=state
                self.assertIn("PRIOR_ENDPOINT_OR_PROVENANCE_REVIEW",self.call()["reason_codes"])

    def test_pending_order_blocks(self):
        self.snapshot["tables"]["test_orders"]=[{"status":"active"}]
        self.assertIn("PENDING_ORDER_REVIEW",self.call()["reason_codes"])

    def test_medication_timing_blocks(self):
        self.snapshot["tables"]["medications"]=[{"start_at":"2026-07-01"}]
        self.assertIn("POST_BASELINE_MEDICATION_CHANGE_REVIEW",self.call()["reason_codes"])

    def test_safety_context_blocks(self):
        self.snapshot["tables"]["clinical_contexts"][0]["dialysis_status"]="receiving"
        self.assertIn("SPECIAL_OR_UNCERTAIN_CONTEXT",self.call()["reason_codes"])

    def test_unrecognized_quality_or_acute_review_blocks(self):
        self.result["assessment"]["clinical_assessment"]["findings"].append({"rule_id":"DET-DQ-001","status":"CONFLICTING_SPECIMEN_RESULTS"})
        self.assertIn("DETECTION_ADDITIONAL_REVIEW",self.call()["reason_codes"])
        self.result["assessment"]["clinical_assessment"]["acute_review_status"]="urgent_review"
        self.assertIn("DETECTION_CONTEXT_OR_ELIGIBILITY_REVIEW",self.call()["reason_codes"])

    def test_cross_cohort_identity_rejected(self):
        self.result["assessment"]["patient_id"]="SYN-REPLAY-B000"
        with self.assertRaises(ValueError):self.call()
