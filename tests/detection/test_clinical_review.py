"""Clinical-review draft rule tests (not clinical validation or final route tests)."""
import copy
import os
from pathlib import Path
import unittest

from agents.detection.data_loader import PatientDataLoader,read_json
from agents.detection.snapshot_builder import SnapshotBuilder
from agents.detection.screening import evaluate_screening,load_screening_policy
from agents.detection.testing_assessment import evaluate_testing,load_testing_policy
from agents.detection.monitoring import evaluate_monitoring,load_monitoring_policy
from agents.detection.clinical_review import evaluate_clinical_review,load_clinical_policy

ROOT=Path(__file__).resolve().parents[2]
OVERRIDE=os.getenv("PREDICTMED_STAGE_A_DIR")
def path(filename,relative):return Path(OVERRIDE)/filename if OVERRIDE else ROOT/relative/filename
DATA=path("PredictMed_Functional_Input.json","data/functional")
SCHEMA=path("patient_dataset.schema.json","schemas")
MANIFEST=path("Scenario_Manifest.json","data/test_fixtures")
POLICY=path("Policy_Profiles.json","config")
ASSESSMENTS=read_json(MANIFEST)["assessments"]

def codes(r):return {f["code"] for f in r["findings"]}

class ClinicalReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.builder=SnapshotBuilder(PatientDataLoader.from_json(DATA,SCHEMA))
    def inputs(self,a,mock=True):
        s=self.builder.build(a["patient_id"],a["as_of_at"]);n=a["policy_profile"]
        sc=evaluate_screening(s,load_screening_policy(n,POLICY))
        ts=evaluate_testing(s,sc,load_testing_policy(n,POLICY),synthetic_test_mode=mock)
        mon=evaluate_monitoring(s,sc,ts,load_monitoring_policy(n,POLICY))
        return s,sc,ts,mon,load_clinical_policy(n,POLICY)
    def evaluate(self,a,mock=True):return evaluate_clinical_review(*self.inputs(a,mock))
    def cases(self,t):return [a for a in ASSESSMENTS if a["test_id"]==t]
    def results(self,t,**kwargs):return [self.evaluate(a,**kwargs) for a in self.cases(t)]

    def test_no_evidence_not_unknown(self):
        self.assertEqual(self.results("T001")[0]["ckd_evidence_status"],"NO_EVIDENCE_IN_AVAILABLE_RECORDS")
        self.assertEqual(self.results("T002")[0]["ckd_evidence_status"],"UNKNOWN_CKD_STATUS")

    def test_censored_can_support_negative(self):
        self.assertEqual(self.results("T031")[0]["ckd_evidence_status"],"NO_EVIDENCE_IN_AVAILABLE_RECORDS")

    def test_persistent_acr_not_diagnosis(self):
        r=self.results("T032")[0];self.assertEqual(r["ckd_evidence_status"],"POSSIBLE_CKD")
        self.assertEqual(r["chronicity_status"],"supported")

    def test_single_low_no_chronicity(self):
        r=self.results("T033")[0];self.assertEqual(r["chronicity_status"],"not_established")
        self.assertIn("CONFIRM_GFR_REVIEW",codes(r))

    def test_calendar_and_90day_boundaries(self):
        self.assertEqual([r["chronicity_status"] for r in self.results("T034")],["not_established","supported","not_established","supported"])

    def test_intervening_normal_and_acute(self):
        r=self.results("T035")[0];self.assertNotEqual(r["chronicity_status"],"supported");self.assertTrue(r["possible_aki"])

    def test_reviewed_imaging_support(self):
        r=self.results("T036")[0];self.assertEqual(r["ckd_evidence_status"],"POSSIBLE_CKD");self.assertEqual(r["chronicity_status"],"supported")

    def test_known_ckd_not_removed_by_normal_labs(self):
        self.assertEqual(self.results("T037")[0]["ckd_evidence_status"],"DOCUMENTED_CONFIRMED_CKD")

    def test_random_acr_confirm(self):
        self.assertIn("CONFIRM_ACR_REVIEW",codes(self.results("T039")[0]))

    def test_two_of_three_and_duplicate(self):
        r=self.results("T040")[0];self.assertIn("ALBUMINURIA_PERSISTENCE_SUPPORTED",codes(r));self.assertEqual(r["chronicity_status"],"supported")
        r=self.results("T041")[0];self.assertIn("CONFIRMATION_INCOMPLETE",codes(r));self.assertNotIn("ALBUMINURIA_PERSISTENCE_SUPPORTED",codes(r));self.assertTrue(r["clinical_review_needed"])

    def test_transient_confounded(self):
        r=self.results("T042")[0];self.assertIn("CONTEXT_UNCERTAIN_OR_CONFOUNDED",codes(r));self.assertNotEqual(r["chronicity_status"],"supported")

    def test_meaningful_change_strict(self):
        a,b=self.results("T043");self.assertNotIn("EGFR_CHANGE_REVIEW",codes(a));self.assertIn("EGFR_CHANGE_REVIEW",codes(b))

    def test_post_therapy_strict(self):
        a,b=self.results("T044");self.assertIn("EGFR_CHANGE_REVIEW",codes(a));self.assertNotIn("POST_THERAPY_DECLINE_REVIEW",codes(a));self.assertIn("POST_THERAPY_DECLINE_REVIEW",codes(b))

    def test_unknown_medication_start(self):
        r=self.results("T045")[0];self.assertIn("MEDICATION_TIMING_UNKNOWN",codes(r));self.assertNotIn("POST_THERAPY_DECLINE_REVIEW",codes(r))

    def test_acr_doubling_inclusive(self):
        a,b=self.results("T046");self.assertNotIn("ACR_DOUBLING_REVIEW",codes(a));self.assertIn("ACR_DOUBLING_REVIEW",codes(b))

    def test_acute_absolute_and_relative_inclusive(self):
        for t,criterion in [("T047","SCR_ABSOLUTE"),("T048","SCR_RELATIVE")]:
            r=self.results(t)[0];self.assertTrue(r["possible_aki"])
            self.assertIn(criterion,next(f["detail"]["criteria"] for f in r["findings"] if f["code"]=="POSSIBLE_AKI_REVIEW"))

    def test_urine_output_strict(self):
        a,b=self.results("T049");self.assertTrue(a["possible_aki"]);self.assertFalse(b["possible_aki"])

    def test_date_only_48h_uncertain(self):
        r=self.results("T050")[0];self.assertFalse(r["possible_aki"]);self.assertEqual(r["aki_evidence_status"],"timing_unresolved")

    def test_g5_alone_not_urgent(self):
        r=self.results("T051")[0];self.assertFalse(r["urgent_review"]);self.assertIn("ADVANCED_GFR",r["referral_review_reasons"])

    def test_urgent_complication_and_alert(self):
        for r in self.results("T052"):self.assertTrue(r["urgent_review"]);self.assertTrue(r["possible_aki"])

    def test_acr_referral_exact_boundary(self):
        a,b=self.results("T053");self.assertIn("PERSISTENT_HIGH_ACR",a["referral_review_reasons"]);self.assertNotIn("PERSISTENT_HIGH_ACR",b["referral_review_reasons"]);self.assertTrue(b["clinical_review_needed"])

    def test_hematuria_referral(self):
        self.assertIn("ALBUMINURIA_HEMATURIA",self.results("T054")[0]["referral_review_reasons"])

    def test_nice_accelerated_separate(self):
        self.assertIn("NICE_ACCELERATED_REVIEW",codes(self.results("T055")[0]))
        self.assertNotIn("NICE_ACCELERATED_REVIEW",codes(self.results("T056")[0]))

    def test_equivalent_units_no_false_change(self):
        r=self.results("T063")[0];self.assertFalse(r["possible_aki"]);self.assertNotIn("ACR_DOUBLING_REVIEW",codes(r))

    def test_conflicting_values_review(self):
        self.assertIn("DISCORDANT_RESULTS",codes(self.results("T066")[0]))

    def test_corrected_result_changes_evidence(self):
        a,b=self.results("T067");self.assertEqual(a["ckd_evidence_status"],"POSSIBLE_CKD");self.assertEqual(b["ckd_evidence_status"],"NO_EVIDENCE_IN_AVAILABLE_RECORDS")

    def test_claim_only_not_confirmed(self):
        r=self.results("T076")[0];self.assertEqual(r["ckd_evidence_status"],"POSSIBLE_CKD");self.assertIn("CLAIM_DIAGNOSIS_UNVERIFIED",codes(r))

    def test_unknown_confounder(self):
        r=self.results("T087")[0];self.assertIn("CONTEXT_UNCERTAIN_OR_CONFOUNDED",codes(r));self.assertEqual(r["chronicity_status"],"not_established")

    def test_preliminary_critical_preserved(self):
        r=self.results("T088")[0];self.assertTrue(r["urgent_review"]);self.assertTrue(r["clinical_review_needed"])

    def test_no_unapproved_kfre_threshold(self):
        r=self.results("T090")[0];self.assertIn("VERIFIED_CAUSE_UNCERTAIN",r["referral_review_reasons"])
        self.assertIn("EXTERNAL_RISK_THRESHOLD_UNRESOLVED",codes(r))

    def test_repeatability_and_audit_not_used(self):
        args=self.inputs(self.cases("T052")[0]);expected=copy.deepcopy(args)
        r=evaluate_clinical_review(*args);self.assertEqual(args,expected)
        args[0]["audit"]={"fake":"not_yet_visible"};self.assertEqual(r,evaluate_clinical_review(*args))

def checkpoint(a):
    def test(self):
        args=self.inputs(a);r=evaluate_clinical_review(*args);s=args[0]
        self.assertFalse(r["clinical_approval"])
        self.assertIn(r["ckd_evidence_status"],{"UNKNOWN_CKD_STATUS","NO_EVIDENCE_IN_AVAILABLE_RECORDS","POSSIBLE_CKD","DOCUMENTED_CONFIRMED_CKD"})
        visible=set(s["selected_events"])|set(s["review_events"])
        for f in r["findings"]:self.assertTrue(set(f["event_ids"])<=visible)
        if r["urgent_review"] or r["possible_aki"]:self.assertTrue(r["clinical_review_needed"])
    return test

for a in ASSESSMENTS:setattr(ClinicalReviewTests,"test_checkpoint_"+a["expected_output_ref"].replace("-","_"),checkpoint(a))
