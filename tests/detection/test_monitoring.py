"""Draft categories and monitoring tests; not clinical validation."""
import copy
import os
from pathlib import Path
import unittest

from agents.detection.data_loader import PatientDataLoader,read_json
from agents.detection.snapshot_builder import SnapshotBuilder
from agents.detection.screening import evaluate_screening,load_screening_policy
from agents.detection.testing_assessment import evaluate_testing,load_testing_policy
from agents.detection.monitoring import evaluate_monitoring,load_monitoring_policy,classify_g,classify_a

ROOT=Path(__file__).resolve().parents[2]
OVERRIDE=os.getenv("PREDICTMED_STAGE_A_DIR")
def path(filename,relative):return Path(OVERRIDE)/filename if OVERRIDE else ROOT/relative/filename
DATA=path("PredictMed_Functional_Input.json","data/functional")
SCHEMA=path("patient_dataset.schema.json","schemas")
MANIFEST=path("Scenario_Manifest.json","data/test_fixtures")
POLICY=path("Policy_Profiles.json","config")
ASSESSMENTS=read_json(MANIFEST)["assessments"]

MATRIX={"G1":(1,1,3),"G2":(1,1,3),"G3a":(1,2,3),"G3b":(2,3,3),"G4":(3,3,"4+"),"G5":("4+","4+","4+")}
G_BOUNDARIES={"90":"G1","89.99":"G2","60":"G2","59.99":"G3a","45":"G3a","44.99":"G3b","30":"G3b","29.99":"G4","15":"G4","14.99":"G5"}
A_BOUNDARIES={"29.99_mg/g":"A1","30_mg/g":"A2","299.99_mg/g":"A2","300_mg/g":"A3","2.99_mg/mmol":"A1","3_mg/mmol":"A2","29.99_mg/mmol":"A2","30_mg/mmol":"A3"}

class MonitoringTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.builder=SnapshotBuilder(PatientDataLoader.from_json(DATA,SCHEMA))
    def inputs(self,a,mock=True):
        s=self.builder.build(a["patient_id"],a["as_of_at"]);n=a["policy_profile"]
        sc=evaluate_screening(s,load_screening_policy(n,POLICY))
        ts=evaluate_testing(s,sc,load_testing_policy(n,POLICY),synthetic_test_mode=mock)
        return s,sc,ts,load_monitoring_policy(n,POLICY)
    def evaluate(self,a,mock=True):return evaluate_monitoring(*self.inputs(a,mock))
    def cases(self,test):return [a for a in ASSESSMENTS if a["test_id"]==test]
    def results(self,test,**kwargs):return [self.evaluate(a,**kwargs) for a in self.cases(test)]

    def test_healthy_no_matrix_or_schedule(self):
        r=self.results("T001")[0]
        self.assertEqual((r["G"],r["A"]),("G1","A1"));self.assertIsNone(r["matrix_suggested_assessments_per_year"])
        self.assertTrue(all(t["due_status"]=="not_applicable" for t in r["routine_tasks"].values()))

    def test_unknown_a_annual_minimum(self):
        r=self.results("T019")[0]
        self.assertEqual((r["G"],r["A"]),("G3b","A_UNKNOWN"));self.assertIsNone(r["matrix_suggested_assessments_per_year"])
        self.assertTrue(r["annual_minimum_draft"]);self.assertEqual(r["routine_tasks"]["eGFR"]["due_status"],"overdue")
        self.assertTrue(r["routine_tasks"]["uACR"]["recorded_gap"])

    def test_due_boundary(self):
        r=self.results("T020")
        self.assertEqual([x["routine_tasks"]["eGFR"]["due_status"] for x in r],["approaching_due","due_today","overdue"])
        self.assertTrue(all(x["routine_tasks"]["uACR"]["due_status"]=="not_due" for x in r))

    def test_month_end_and_leap_year(self):
        r=self.results("T021")
        self.assertEqual([x["routine_tasks"]["eGFR"]["due_date"] for x in r],["2027-02-28"]*2+["2028-02-29"]*3)
        self.assertEqual([x["routine_tasks"]["eGFR"]["due_status"] for x in r],["due_today","overdue","not_due","due_today","overdue"])

    def test_signed_override(self):
        r=self.results("T022")[0]
        self.assertEqual(r["routine_tasks"]["eGFR"]["due_date"],"2026-12-01")
        self.assertEqual(r["routine_tasks"]["eGFR"]["due_source"],"clinician_plan_date")
        self.assertEqual(r["routine_tasks"]["eGFR"]["due_status"],"overdue")

    def test_post_aki_separate(self):
        r=self.results("T023")[0]["separate_tasks"][0]
        self.assertEqual((r["task"],r["due_date"],r["due_status"]),("AKI_followup","2026-12-01","overdue"))
        self.assertEqual(r["minimum_surveillance_years"],3)

    def test_pending_does_not_reset_overdue(self):
        r=self.results("T024")[0]["routine_tasks"]["uACR"]
        self.assertEqual(r["due_status"],"overdue");self.assertTrue(r["pending_followup"]);self.assertTrue(r["avoid_duplicate_order"])

    def test_bounded_classification(self):
        r=self.results("T031")[0];self.assertEqual((r["G"],r["A"]),("G_UNKNOWN","A1"))

    def test_nondiagnostic_normal_known_ckd(self):
        r=self.results("T037")[0];self.assertTrue(r["documented_ckd"]);self.assertEqual((r["G"],r["A"]),("G1","A1"))
        self.assertTrue(r["annual_minimum_draft"])

    def test_confirmatory_task_not_routine(self):
        r=self.results("T038")[0]
        self.assertEqual(r["separate_tasks"][0]["task"],"confirmatory_GFR")
        self.assertEqual(r["separate_tasks"][0]["due_status"],"overdue")
        self.assertEqual(r["routine_tasks"]["eGFR"]["due_status"],"not_applicable")

    def test_confounded_historical_not_latest_category(self):
        r=self.results("T042")[0];self.assertEqual(r["A"],"A1")

    def test_mock_derived_only_in_test_mode(self):
        self.assertEqual(self.results("T061")[0]["A"],"A2")
        self.assertEqual(self.results("T061",mock=False)[0]["A"],"A_UNKNOWN")

    def test_coarse_only_in_test_mode(self):
        self.assertEqual(self.results("T059")[0]["G"],"G3a")
        self.assertEqual(self.results("T059",mock=False)[0]["G"],"G_UNKNOWN")

    def test_special_context_no_stable_staging(self):
        for r in self.results("T071")+self.results("T073")+self.results("T074"):
            self.assertFalse(r["stable_routine_scope"]);self.assertEqual(r["G"],"G_UNKNOWN")
            self.assertIsNone(r["matrix_suggested_assessments_per_year"])

    def test_correction_changes_category(self):
        a,b=self.results("T067");self.assertEqual((a["G"],b["G"]),("G3a","G2"))

    def test_non_diabetic_no_generic_deadline(self):
        r=self.results("T017")[0]
        self.assertTrue(all(x["due_date"] is None for x in r["routine_tasks"].values()))

    def test_payer_period_not_clinical_due(self):
        r=self.results("T089")[0]
        self.assertTrue(all(x["due_status"]=="overdue" for x in r["routine_tasks"].values()))

    def test_comparator_exact_boundary(self):
        p=load_monitoring_policy(path=POLICY);row={"raw_unit":"mg/g","result_value":30,"comparator":"lt"}
        self.assertEqual(classify_a(row,p),"A1")
        row["comparator"]="le";self.assertIsNone(classify_a(row,p))
        row["result_value"]=300;row["comparator"]="ge";self.assertEqual(classify_a(row,p),"A3")
        g={"raw_unit":"mL/min/1.73m2","gfr_indexing":"indexed_1.73m2","result_value":90,"comparator":"gt"}
        self.assertEqual(classify_g(g),"G1")

    def test_plan_conflict_preserves_unknown(self):
        s,sc,ts,p=self.inputs(self.cases("T022")[0]);r=copy.deepcopy(s["tables"]["care_plans"][0]);r["event_id"]="test-conflict"
        s["tables"]["care_plans"].append(r)
        result=evaluate_monitoring(s,sc,ts,p)
        self.assertIsNone(result["routine_tasks"]["eGFR"]["due_date"])
        self.assertIn("PLAN_CONFLICT_OR_UNVERIFIED",[f["code"] for f in result["findings"]])

    def test_repeatability_no_mutation(self):
        args=self.inputs(self.cases("T019")[0]);previous=copy.deepcopy(args)
        self.assertEqual(evaluate_monitoring(*args),evaluate_monitoring(*args));self.assertEqual(args,previous)

def grid_case(a):
    def test(self):
        r=self.evaluate(a);g,ac=a["variant_name"].split("A");ac="A"+ac
        self.assertEqual((r["G"],r["A"]),(g,ac))
        self.assertEqual(r["matrix_suggested_assessments_per_year"],MATRIX[g][int(ac[1])-1])
        self.assertFalse(r["matrix_is_automatic_due_date"])
        if g not in {"G5"}:self.assertNotEqual(r["routine_tasks"]["eGFR"]["due_source"],"matrix")
    return test

def boundary(a):
    def test(self):
        r=self.evaluate(a)
        if a["test_id"]=="T029":self.assertEqual(r["G"],G_BOUNDARIES[a["variant_name"].removeprefix("egfr_")])
        else:
            self.assertEqual(r["A"],A_BOUNDARIES[a["variant_name"]])
            if a["variant_name"] in {"300_mg/g","30_mg/mmol"}:self.assertIn("UPPER_ACR_BOUNDARY_DRAFT",[f["code"] for f in r["findings"]])
    return test

def checkpoint(a):
    def test(self):
        args=self.inputs(a);r=evaluate_monitoring(*args);s=args[0]
        self.assertFalse(r["clinical_approval"]);self.assertFalse(r["matrix_is_automatic_due_date"])
        if not r["documented_ckd"] or not r["stable_routine_scope"]:self.assertIsNone(r["matrix_suggested_assessments_per_year"])
        visible=set(s["selected_events"])|set(s["review_events"])
        for f in r["findings"]:self.assertTrue(set(f["event_ids"])<=visible)
        for t in r["routine_tasks"].values():
            if t["due_status"]=="overdue":self.assertTrue(t["current_task_unmet"]);self.assertIsNotNone(t["due_date"])
    return test

for a in ASSESSMENTS:
    name=a["expected_output_ref"].replace("-","_")
    setattr(MonitoringTests,"test_checkpoint_"+name,checkpoint(a))
    if a["test_id"]=="T018":setattr(MonitoringTests,"test_grid_"+name,grid_case(a))
    if a["test_id"] in {"T029","T030"}:setattr(MonitoringTests,"test_boundary_"+name,boundary(a))
