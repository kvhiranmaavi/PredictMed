"""Protect the remaining acceptance evidence without changing clinical rules."""
from copy import deepcopy
import unittest

from agents.detection.data_loader import PatientDataLoader, read_json
from agents.detection.workflow import DetectionWorkflow
from audit_ml_discrepancies import trace
from audit_clinical_assertions import scenario_checks
from validate_detection_acceptance import lifecycle, paths, unique


class ClinicalAssertionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p = paths()
        cls.wf = DetectionWorkflow(
            PatientDataLoader.from_json(cls.p["input"], cls.p["schema"]),
            policy_path=cls.p["policy"], ml_path=cls.p["ml_policy"],
            output_schema=cls.p["output_schema"])
        cls.cases = unique(read_json(cls.p["manifest"])["assessments"], "expected_output_ref")
        cls.oracle = unique(read_json(cls.p["expected"])["expected_results"], "expected_output_ref")

    def checks(self, ref, state, normal=None):
        return scenario_checks(self.cases[ref], state, self.oracle[ref],
                               normal or state, self.p["policy"])

    def state(self, ref):
        return trace(self.wf, self.cases[ref], {})

    def test_due_lifecycle_assertions_and_negative_probe(self):
        for pos, status in enumerate(("APPROACHING_DUE", "DUE_TODAY", "OVERDUE"), 1):
            ref = f"T020-V01-C0{pos}"
            case, oracle = self.cases[ref], self.oracle[ref]
            result = self.state(ref)["result"]
            result = deepcopy(result)
            def probe():
                return lifecycle(case, oracle, {ref: result}, {}, {},
                                 self.wf.builder, [])
            baseline = probe()
            self.assertTrue(all(c["pass"] for c in baseline["checks"]))
            self.assertEqual(baseline["unverified"], [])
            findings = result["clinical_assessment"]["findings"]
            result["clinical_assessment"]["findings"] = [
                f for f in findings if not (f["rule_id"] == "DET-MON-005" and f["status"] == status)]
            negative = probe()
            self.assertFalse(next(c["pass"] for c in negative["checks"]
                                  if c["assertion"] == "evaluated calendar boundary finding published"))

    def test_t033_raw_and_stable_categories_are_distinct(self):
        ref = "T033-V01-C01"
        state = self.state(ref)
        self.assertTrue(all(c["pass"] for c in self.checks(ref, state)))
        altered = deepcopy(state)
        altered["monitoring"]["G"] = "G3a"
        self.assertFalse(next(c["pass"] for c in self.checks(ref, altered)
                              if c["assertion"] == "stable public category withheld"))

    def test_t043_negative_boundary_probe(self):
        ref = "T043-V01-C01"
        state = self.state(ref)
        self.assertTrue(all(c["pass"] for c in self.checks(ref, state)))
        state["clinical"]["findings"].append({"code": "EGFR_CHANGE_REVIEW"})
        self.assertFalse(next(c["pass"] for c in self.checks(ref, state)
                              if c["assertion"] == "clinical finding EGFR_CHANGE_REVIEW"))

    def test_t085_specific_test_gap(self):
        ref = "T085-V01-C02"
        state = self.state(ref)
        self.assertTrue(all(c["pass"] for c in self.checks(ref, state)))
        state["testing"]["tests"]["eGFR"]["gap"] = True
        self.assertFalse(next(c["pass"] for c in self.checks(ref, state)
                              if c["assertion"] == "no GFR gap"))

    def test_t086_clinical_closure_not_implied_by_fulfillment(self):
        for pos in (1, 2, 3):
            ref = f"T086-V01-C0{pos}"
            state = self.state(ref)
            self.assertTrue(all(c["pass"] for c in self.checks(ref, state)))
