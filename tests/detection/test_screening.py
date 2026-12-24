"""Screening-only tests; full route/clinical acceptance is a later phase."""
import copy
import os
from datetime import date
from pathlib import Path
import unittest

from agents.detection.data_loader import PatientDataLoader, read_json
from agents.detection.snapshot_builder import SnapshotBuilder
from agents.detection.screening import evaluate_screening, load_screening_policy, duration_met

ROOT=Path(__file__).resolve().parents[2]
OVERRIDE=os.getenv("PREDICTMED_STAGE_A_DIR")
def path(filename,relative):
    return Path(OVERRIDE)/filename if OVERRIDE else ROOT/relative/filename

DATA=path("PredictMed_Functional_Input.json","data/functional")
SCHEMA=path("patient_dataset.schema.json","schemas")
MANIFEST=path("Scenario_Manifest.json","data/test_fixtures")
POLICY=path("Policy_Profiles.json","config")
ASSESSMENTS=read_json(MANIFEST)["assessments"]


class ScreeningTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.builder=SnapshotBuilder(PatientDataLoader.from_json(DATA,SCHEMA))

    def evaluate(self,a,profile=None):
        return evaluate_screening(self.builder.build(a["patient_id"],a["as_of_at"]),
                                  load_screening_policy(profile or a["policy_profile"],POLICY))

    def cases(self,test_id):
        return [a for a in ASSESSMENTS if a["test_id"]==test_id]

    def result(self,test_id):
        return [self.evaluate(a) for a in self.cases(test_id)]

    def test_healthy_no_automatic_indication(self):
        r=self.result("T001")[0]
        self.assertEqual(r["risk_indication"],"not_indicated_in_record")
        self.assertFalse(r["indicated_tests"])
        self.assertFalse(r["routine_interval_months"])

    def test_unknown_history_not_negative(self):
        r=self.result("T002")[0]
        self.assertEqual(r["risk_indication"],"unknown")
        self.assertIn("RISK_HISTORY_UNKNOWN",r["review_reasons"])

    def test_htn_pair_no_generic_due_interval(self):
        r=self.result("T003")[0]
        self.assertEqual(r["indicated_tests"],["eGFR","uACR"])
        self.assertEqual(r["routine_interval_months"],{})

    def test_age_and_obesity_alone_no_auto_screen(self):
        for r in self.result("T005"):
            self.assertEqual(r["risk_indication"],"not_indicated_in_record")
            self.assertFalse(r["routine_interval_months"])

    def test_t2_from_diagnosis(self):
        r=self.result("T006")[0]
        self.assertEqual(r["routine_interval_months"],{"eGFR":12,"uACR":12})
        self.assertIn("DIABETES_ANNUAL_REQUIRED",r["risk_reasons"])

    def test_t1_boundary(self):
        a,b,c=self.result("T007")
        self.assertEqual(a["t1_duration_status"],["NOT_YET_ELIGIBLE"])
        self.assertEqual(a["indicated_tests"],[])
        for r in (b,c):
            self.assertEqual(r["t1_duration_status"],["T1_ANNUAL_REQUIRED"])
            self.assertEqual(r["routine_interval_months"],{"eGFR":12,"uACR":12})

    def test_t1_unknown_and_partial_onset(self):
        for r in self.result("T008"):
            self.assertEqual(r["risk_indication"],"unknown")
            self.assertIn("DURATION_UNKNOWN",r["review_reasons"])
            self.assertEqual(r["routine_interval_months"],{})

    def test_t1_other_risk_independent(self):
        r=self.result("T009")[0]
        self.assertEqual(r["indicated_tests"],["eGFR","uACR"])
        self.assertIn("SYN:HTN",r["risk_reasons"])
        self.assertEqual(r["routine_interval_months"],{})

    def test_medication_gfr_only_nice(self):
        r=self.result("T010")[0]
        self.assertEqual(r["indicated_tests"],["eGFR"])
        self.assertEqual(r["routine_interval_months"],{"eGFR":12})
        self.assertIn("MEDICATION_MONITORING_REVIEW",r["risk_reasons"])
        base=self.evaluate(self.cases("T010")[0],"KDIGO_ADA_DRAFT")
        self.assertFalse(base["routine_interval_months"])

    def test_nice_earlier_t1_baseline_not_ada_annual(self):
        r=self.evaluate(self.cases("T007")[0],"NICE_DRAFT")
        self.assertEqual(r["indicated_tests"],["eGFR","uACR"])
        self.assertEqual(r["routine_interval_months"],{})

    def test_age_and_special_context(self):
        child=self.result("T071")[0]
        adult,unknown=self.result("T072")
        self.assertEqual(child["adult_status"],"child")
        self.assertFalse(child["ordinary_screening_scope"])
        self.assertEqual(adult["adult_status"],"adult")
        self.assertEqual(adult["pathway"],"known_ckd_monitoring")
        self.assertEqual(unknown["adult_status"],"unknown")
        self.assertFalse(unknown["ordinary_screening_scope"])
        for r in self.result("T073")+self.result("T074"):
            self.assertEqual(r["pathway"],"alternative_context_review")
            self.assertFalse(r["ordinary_screening_scope"])

    def test_new_diagnosis_changes_indication(self):
        before,after=self.result("T085")
        self.assertFalse(before["indicated_tests"])
        self.assertEqual(after["indicated_tests"],["eGFR","uACR"])

    def test_partial_range_and_leap_anniversary(self):
        self.assertIsNone(duration_met({"value":"2021-12","precision":"month"},date(2026,12,22),5))
        self.assertTrue(duration_met("2021-12",date(2026,12,31),5))
        self.assertFalse(duration_met("2021-12",date(2026,11,30),5))
        self.assertTrue(duration_met("2020-02-29",date(2025,2,28),5))

    def test_unknown_policy_rejected(self):
        with self.assertRaises(ValueError): load_screening_policy("invalid",POLICY)

    def test_unverified_htn_not_indicated(self):
        a=self.cases("T003")[0]
        s=self.builder.build(a["patient_id"],a["as_of_at"])
        for row in s["tables"]["conditions"]:
            if row["code"]=="SYN:HTN": row["verification_status"]="unconfirmed"
        r=evaluate_screening(s,load_screening_policy(path=POLICY))
        self.assertEqual(r["risk_indication"],"unknown")
        self.assertFalse(r["indicated_tests"])

    def test_runtime_ignores_audit_and_manifest_fields(self):
        a=self.cases("T085")[0]
        s=self.builder.build(a["patient_id"],a["as_of_at"])
        p=load_screening_policy(path=POLICY)
        original=evaluate_screening(s,p)
        s["audit"]={"excluded_event_reasons":{"fake":"not_yet_visible"}}
        s["expected_result"]={"indicated_tests":["eGFR"]}
        self.assertEqual(evaluate_screening(s,p),original)

    def test_screening_repeatable_and_no_mutation(self):
        a=self.cases("T003")[0]
        s=self.builder.build(a["patient_id"],a["as_of_at"])
        expected=copy.deepcopy(s);p=load_screening_policy(path=POLICY)
        self.assertEqual(evaluate_screening(s,p),evaluate_screening(s,p))
        self.assertEqual(s,expected)


def risk_variant(a):
    def test(self):
        r=self.evaluate(a)
        self.assertEqual(r["risk_indication"],"indicated")
        self.assertEqual(r["indicated_tests"],["eGFR","uACR"])
        self.assertFalse(r["routine_interval_months"])
    return test


def checkpoint(a):
    def test(self):
        r=self.evaluate(a)
        self.assertFalse(r["clinical_approval"])
        self.assertIn(r["risk_indication"],{"indicated","unknown","not_indicated_in_record"})
        self.assertTrue(set(r["indicated_tests"])<={"eGFR","uACR"})
        self.assertTrue(set(r["routine_interval_months"])<=set(r["indicated_tests"]))
        s=self.builder.build(a["patient_id"],a["as_of_at"])
        for finding in r["evidence"]:
            self.assertTrue(set(finding["event_ids"])<=set(s["selected_events"]))
    return test


for a in ASSESSMENTS:
    name=a["expected_output_ref"].replace("-","_")
    setattr(ScreeningTests,"test_checkpoint_"+name,checkpoint(a))
    if a["test_id"]=="T004":
        setattr(ScreeningTests,"test_risk_variant_"+name,risk_variant(a))
