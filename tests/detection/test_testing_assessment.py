"""Testing-assessment contract checks, not full clinical decision acceptance."""
import copy
import os
from datetime import date
from pathlib import Path
import unittest

from agents.detection.data_loader import PatientDataLoader,read_json
from agents.detection.snapshot_builder import SnapshotBuilder
from agents.detection.screening import evaluate_screening,load_screening_policy
from agents.detection.testing_assessment import evaluate_testing,load_testing_policy,add_months

ROOT=Path(__file__).resolve().parents[2]
OVERRIDE=os.getenv("PREDICTMED_STAGE_A_DIR")
def path(filename,relative):
    return Path(OVERRIDE)/filename if OVERRIDE else ROOT/relative/filename

DATA=path("PredictMed_Functional_Input.json","data/functional")
SCHEMA=path("patient_dataset.schema.json","schemas")
MANIFEST=path("Scenario_Manifest.json","data/test_fixtures")
POLICY=path("Policy_Profiles.json","config")
ASSESSMENTS=read_json(MANIFEST)["assessments"]

class AssessmentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.builder=SnapshotBuilder(PatientDataLoader.from_json(DATA,SCHEMA))

    def evaluate(self,a,mock=True,**kwargs):
        s=self.builder.build(a["patient_id"],a["as_of_at"])
        name=a["policy_profile"]
        p=load_screening_policy(name,POLICY)
        return evaluate_testing(s,evaluate_screening(s,p),load_testing_policy(name,POLICY),synthetic_test_mode=mock,**kwargs)

    def cases(self,test_id):return [a for a in ASSESSMENTS if a["test_id"]==test_id]
    def results(self,test_id,**kwargs):return [self.evaluate(a,**kwargs) for a in self.cases(test_id)]
    def test_no_indication_no_gap(self):
        self.assertFalse(any(r["gap"] for r in self.results("T001")[0]["tests"].values()))

    def test_baseline_no_invented_due(self):
        r=self.results("T003")[0]
        self.assertEqual(r["pair_status"],"baseline_gap")
        for t in r["tests"].values():self.assertTrue(t["gap"]);self.assertIsNone(t["draft_due_date"])

    def test_creatinine_not_gfr(self):
        r=self.results("T011")[0]
        self.assertTrue(r["tests"]["eGFR"]["gap"])
        self.assertFalse(r["tests"]["uACR"]["gap"])

    def test_pcr_not_acr(self):
        r=self.results("T012")[0]
        self.assertTrue(r["tests"]["uACR"]["gap"])
        self.assertEqual(r["pair_status"],"incomplete_pair")

    def test_claim_not_measurement(self):
        r=self.results("T014")[0]["tests"]["eGFR"]
        self.assertTrue(r["gap"]);self.assertFalse(r["result_available"])
        self.assertEqual(r["history_status"],"COMPLETED_RESULT_UNAVAILABLE")
        self.assertTrue(r["result_reconciliation_needed"])

    def test_bounded_attestation(self):
        for r in self.results("T015")[0]["tests"].values():
            self.assertEqual(r["history_status"],"CONFIRMED_NOT_TESTED_WINDOW_ONLY")
            self.assertEqual(r["not_tested_attestations"][0]["start"],"2026-01-01")
            self.assertEqual(r["not_tested_attestations"][0]["end"],"2026-12-22")

    def test_verified_external_pair(self):
        r=self.results("T016")[0]
        self.assertEqual(r["pair_status"],"both_results_recorded")
        self.assertTrue(all(t["result_available"] for t in r["tests"].values()))

    def test_no_interval_non_diabetic(self):
        r=self.results("T017")[0]
        self.assertTrue(all(t["draft_due_date"] is None for t in r["tests"].values()))

    def test_medication_only_overdue(self):
        t=self.results("T010")[0]["tests"]
        self.assertEqual(t["eGFR"]["draft_due_status"],"overdue")
        self.assertFalse(t["uACR"]["indicated"])

    def test_screening_due_boundary(self):
        rows=self.results("T020")
        self.assertEqual([r["tests"]["eGFR"]["draft_due_status"] for r in rows],["approaching_due","due_today","overdue"])

    def test_scheduled_and_overdue_coexist(self):
        r=self.results("T024")[0]["tests"]["uACR"]
        self.assertTrue(r["pending_followup"])
        self.assertTrue(r["avoid_duplicate_order"])
        self.assertTrue(r["current_task_unmet"])
        self.assertEqual(r["draft_due_status"],"overdue")
        self.assertEqual(r["orders"][0]["state"],"scheduled")

    def test_wrong_analyte_no_suppression(self):
        r=self.results("T025")[0]["tests"]["uACR"]
        self.assertTrue(r["gap"]);self.assertFalse(r["avoid_duplicate_order"])

    def test_collected_pending_not_complete(self):
        r=self.results("T026")[0]["tests"]["uACR"]
        self.assertTrue(r["gap"]);self.assertEqual(r["orders"][0]["state"],"result_pending")

    def test_revoked_and_rejected(self):
        for case in self.results("T027"):
            r=case["tests"]["uACR"]
            self.assertTrue(r["gap"]);self.assertFalse(r["pending_followup"])

    def test_replacement_and_cancelled_appointment(self):
        for case in self.results("T028"):
            r=case["tests"]["uACR"]
            self.assertTrue(r["gap"]);self.assertTrue(r["pending_followup"])
            self.assertTrue(r["avoid_duplicate_order"])
            self.assertNotIn("scheduled",[o["state"] for o in r["orders"]])

    def test_mock_derivation_is_explicit(self):
        t=self.results("T061")[0]["tests"]["uACR"]
        self.assertEqual(t["recorded_evidence"][0]["value"],"30")
        self.assertEqual(t["recorded_evidence"][0]["kind"],"mock_derived")
        self.assertFalse(self.results("T061",mock=False)[0]["tests"]["uACR"]["result_available"])

    def test_invalid_pair_not_derived(self):
        for case in self.results("T062"):
            r=case["tests"]["uACR"]
            self.assertTrue(r["gap"]);self.assertFalse(r["recorded_evidence"])
            self.assertTrue(r["result_reconciliation_needed"])

    def test_bounded_not_exact(self):
        r=self.results("T031")[0]["tests"]
        for t in r.values():self.assertEqual(t["recorded_evidence"][0]["kind"],"bounded")

    def test_future_observation_excluded(self):
        r=self.results("T068")[0]["tests"]["uACR"]
        self.assertFalse(r["result_available"]);self.assertEqual(r["orders"][0]["state"],"scheduled")

    def test_delayed_result_resolves_order(self):
        a,b=[r["tests"]["uACR"] for r in self.results("T069")]
        self.assertTrue(a["gap"]);self.assertFalse(b["gap"])
        self.assertEqual(a["orders"][0]["state"],"result_pending")
        self.assertEqual(b["orders"][0]["state"],"fulfilled")

    def test_order_lifecycle(self):
        a,b,c=[r["tests"]["uACR"] for r in self.results("T086")]
        self.assertFalse(a["pending_followup"]);self.assertTrue(b["pending_followup"])
        self.assertFalse(c["pending_followup"]);self.assertTrue(c["result_available"])

    def test_preliminary_not_complete(self):
        r=self.results("T088")[0]["tests"]["eGFR"]
        self.assertFalse(r["result_available"]);self.assertEqual(r["orders"][0]["state"],"result_pending")

    def test_optional_explicit_start(self):
        r=self.results("T016",baseline_start=date(2026,12,22))[0]
        self.assertTrue(any(t["gap"] for t in r["tests"].values()))

    def test_calendar_month_clip(self):
        self.assertEqual(add_months(date(2026,8,31),6),date(2027,2,28))

    def test_repeatability_and_no_audit_leak(self):
        a=self.cases("T069")[0];s=self.builder.build(a["patient_id"],a["as_of_at"]);name=a["policy_profile"]
        p=load_testing_policy(name,POLICY);sc=evaluate_screening(s,load_screening_policy(name,POLICY))
        expected=copy.deepcopy(s);r=evaluate_testing(s,sc,p)
        self.assertEqual(s,expected);s["audit"]={"unexpected":"not_yet_visible"}
        self.assertEqual(r,evaluate_testing(s,sc,p))


def checkpoint(a):
    def test(self):
        r=self.evaluate(a);s=self.builder.build(a["patient_id"],a["as_of_at"])
        self.assertFalse(r["clinical_approval"])
        for t in r["tests"].values():
            if t["gap"]:self.assertTrue(t["indicated"]);self.assertFalse(t["result_available"])
            if t["pending_followup"]:self.assertTrue(t["avoid_duplicate_order"])
            if t["draft_due_status"]=="overdue":self.assertTrue(t["current_task_unmet"])
            for item in t["recorded_evidence"]:
                self.assertTrue(set(item["event_ids"])<=set(s["selected_events"]))
        visible=set(s["selected_events"])|set(s["review_events"])
        for f in r["findings"]:self.assertTrue(set(f["event_ids"])<=visible)
    return test

for a in ASSESSMENTS:
    setattr(AssessmentTests,"test_checkpoint_"+a["expected_output_ref"].replace("-","_"),checkpoint(a))
