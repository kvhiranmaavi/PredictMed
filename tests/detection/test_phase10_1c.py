"""Stage A discrepancy regression tests. No changes to clinical policy or oracle."""
import copy
import unittest
import os

from agents.detection.data_loader import PatientDataLoader, read_json
from agents.detection.workflow import DetectionWorkflow
from agents.detection.assessment_journal import AssessmentJournal
from agents.detection.monitoring import classify_g, classify_a, load_monitoring_policy
from validate_detection_acceptance import paths, t084_counterfactual, lifecycle


class AcceptanceDiscrepancyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.paths = paths(os.getenv("PREDICTMED_STAGE_A_DIR"))
        p = cls.paths
        cls.doc = read_json(p["input"])
        cls.manifest = read_json(p["manifest"])["assessments"]
        cls.expected = {a["expected_output_ref"]: a for a in read_json(p["expected"])["expected_results"]}
        cls.wf = DetectionWorkflow(PatientDataLoader(cls.doc, read_json(p["schema"])),
                                   policy_path=p["policy"], ml_path=p["ml_policy"],
                                   output_schema=p["output_schema"])
        cls.builder = cls.wf.builder

    def cases(self, test):
        return sorted([a for a in self.manifest if a["test_id"] == test],
                      key=lambda a: a["checkpoint_order"])

    def assess(self, a):
        return self.wf.assess(a["patient_id"], a["as_of_at"], a["policy_profile"],
                              synthetic_test_mode=True)

    def test_t033_numerical_bins_not_stable_staging(self):
        a = self.cases("T033")[0]
        s = self.builder.build(a["patient_id"], a["as_of_at"])
        labs = {r["code"]: r for r in s["tables"]["lab_observations"]}
        self.assertEqual(labs["SYN:EGFR"]["result_value"], 52)
        self.assertEqual(labs["SYN:UACR"]["result_value"], 9)
        self.assertEqual(classify_g(labs["SYN:EGFR"]), "G3a")
        self.assertEqual(classify_a(labs["SYN:UACR"], load_monitoring_policy(a["policy_profile"], self.paths["policy"])), "A1")
        self.assertEqual(s["tables"]["clinical_contexts"][0]["gfr_stability"], "uncertain")
        state = dict(patient_id=a["patient_id"], as_of_at=a["as_of_at"], profile=a["policy_profile"],
                     synthetic_test_mode=True, mock_mode=False, adapter=None, mock_endpoint=None)
        for _, node in self.wf.nodes:
            state.update(node(state))
        self.assertFalse(state["monitoring"]["stable_routine_scope"])
        self.assertIsNone(state["monitoring"]["matrix_suggested_assessments_per_year"])
        r = state["result"]
        ca = r["clinical_assessment"]
        self.assertEqual((ca["gfr_category"], ca["albuminuria_category"]), ("G_UNKNOWN", "A_UNKNOWN"))
        self.assertEqual(ca["ckd_status"], "POSSIBLE_CKD")
        self.assertEqual(ca["chronicity_status"], "not_established")
        self.assertIn("CLINICAL_REVIEW", r["routes"])
        self.assertNotIn("ML_PREDICTION", r["routes"])
        # Preserve independent oracle mismatch; do not claim stable staging.
        self.assertEqual(self.expected[a["expected_output_ref"]]["category_assertions"]["gfr_category"], "G3a")
        self.assertEqual(self.expected[a["expected_output_ref"]]["category_assertions"]["albuminuria_category"], "A1")

    def test_t084_original_cross_date_change_not_lab_regression(self):
        a, b = self.cases("T084")
        p, r = self.assess(a), self.assess(b)
        self.assertEqual(p["routes"], ["NO_ACTION_REQUIRED"])
        self.assertEqual(r["routes"], ["DATA_QUALITY_REVIEW"])
        for x in (p, r):
            self.assertEqual(x["clinical_assessment"]["gfr_category"], "G2")
        s = self.builder.build(b["patient_id"], b["as_of_at"])
        coverage = [x for x in s["tables"]["coverage"] if x["domain"] == "diagnoses"]
        self.assertEqual(len(coverage), 1)
        self.assertEqual(coverage[0]["end_at"][:10], a["as_of_at"][:10])
        risk=[f for f in r["clinical_assessment"]["findings"] if f["status"]=="RISK_INDICATION_UNRESOLVED"]
        self.assertEqual(len(risk),1)
        self.assertIn("RISK_HISTORY_INCOMPLETE",risk[0]["missing_reasons"])

    def test_t084_isolated_arrival_leaves_full_assessment_unchanged(self):
        _, b = self.cases("T084")
        r = self.assess(b)
        original = copy.deepcopy(self.doc)
        probe = t084_counterfactual(b, self.doc, self.paths, "python", r, {"synthetic_test_mode": True})
        self.assertTrue(probe["same_assessment"])
        self.assertTrue(probe["counterfactual_correction_selected"])
        self.assertEqual(probe["counterfactual_visibility"], "not_yet_visible")
        self.assertEqual(probe["counterfactual_routes"], ["DATA_QUALITY_REVIEW"])
        self.assertEqual(self.doc, original)
        s = self.builder.build(b["patient_id"], b["as_of_at"])
        self.assertEqual(s["audit"]["excluded_event_reasons"][probe["predecessor_event_id"]], "superseded")
        self.assertIn(probe["correction_event_id"], s["selected_events"])

    def test_t084_probe_rejects_changed_output(self):
        _, b = self.cases("T084")
        changed = copy.deepcopy(self.assess(b))
        changed["routes"] = ["NO_ACTION_REQUIRED"]
        probe = t084_counterfactual(b, self.doc, self.paths, "python", changed, {"synthetic_test_mode": True})
        self.assertFalse(probe["same_assessment"])

    def test_t084_journal_replay_and_correction_finding_identity(self):
        a, b = self.cases("T084")
        p, r = self.assess(a), self.assess(b)
        def categories(x):
            return {f["finding_id"]: f for f in x["clinical_assessment"]["findings"]
                    if f["rule_id"] in {"DET-CKD-001", "DET-CKD-002"}}
        self.assertTrue(categories(p))
        self.assertEqual(categories(p), categories(r))
        j = AssessmentJournal(output_schema=self.paths["output_schema"])
        j.record(p)
        transitions = j.record(r)["transitions"]
        self.assertFalse(any(t["finding_id"] in categories(r) for t in transitions))
        self.assertEqual(j.record(r)["disposition"], "replay")
        self.assertEqual(len(j.snapshot()["assessments"]), 2)

    def test_t084_scored_probe_retains_legacy_diagnostic_and_fails_on_regression(self):
        a,b=self.cases("T084")
        p,r=self.assess(a),self.assess(b)
        ref=b["expected_output_ref"]
        out={a["expected_output_ref"]:p,ref:r}
        by_ref={(a["variant_id"],1):a["expected_output_ref"]}
        probe=t084_counterfactual(b,self.doc,self.paths,"python",r,{"synthetic_test_mode":True})
        args=(b,self.expected[ref],out,by_ref,{},self.builder,[])
        result=lifecycle(*args,t084_probe=probe)
        self.assertTrue(all(c["pass"] for c in result["checks"]))
        self.assertFalse(result["diagnostics"]["legacy_cross_checkpoint_route_equal"])
        bad={**probe,"same_assessment":False}
        result=lifecycle(*args,t084_probe=bad)
        self.assertFalse(result["checks"][-1]["pass"])
