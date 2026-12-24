"""Evidence regression for Phase 10.1D. The original acceptance oracle is intact."""
import copy
import unittest

from agents.detection.data_loader import read_json
from audit_ml_discrepancies import audit, disposition
from validate_detection_acceptance import ROOT


class MLEligibilityDiscrepancyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.baseline = read_json(ROOT / "results/phase10_1C/Acceptance_After_LangGraph.json")
        cls.report = audit(cls.baseline)
        cls.rows = {r["ref"]: r for r in cls.report["rows"]}

    def test_all_discrepancies_audited(self):
        self.assertEqual(self.report["checkpoint_count"], 177)
        self.assertEqual(len(self.rows), 43)
        expected = {r["ref"] for r in self.baseline["checkpoints"]
                    if r["ml_actual"] != r["ml_expected"] or not r["ordinary_status_match"]}
        self.assertEqual(set(self.rows), expected)
        self.assertEqual(self.report["classifications"], {
            "history_and_endpoint_precedence": 36, "clinical_hold_precedence": 6,
            "endpoint_and_contract_precedence": 1})

    def test_missing_history_and_endpoint_independent(self):
        row = self.rows["T012-V01-C01"]["ordinary"]
        self.assertEqual(row["clinical"]["ckd_status"], "DOCUMENTED_CONFIRMED_CKD")
        self.assertEqual(row["data_readiness"]["history_status"], "insufficient_history")
        self.assertEqual(row["data_readiness"]["endpoint_status"], "unknown")
        self.assertIn("PRIOR_TARGET_EVENT_UNKNOWN", row["ml_eligibility"]["reason_codes"])

    def test_safety_hold_keeps_clinical_findings(self):
        for ref in ("T018-V16-C01", "T029-V10-C01", "T035-V01-C01", "T051-V01-C01"):
            row = self.rows[ref]["ordinary"]
            self.assertEqual(row["ml_eligibility"]["status"], "safety_hold")
            self.assertTrue(row["clinical"]["findings"])
            self.assertEqual(row["data_readiness"]["history_status"], "insufficient_history")

    def test_candidate_history_does_not_authorize_prediction(self):
        row = self.rows["T072-V01-C01"]["ordinary"]
        self.assertEqual(row["data_readiness"]["history_status"], "candidate_history")
        self.assertEqual(row["data_readiness"]["endpoint_status"], "unknown")
        self.assertFalse(row["ml_eligibility"]["model_contract_ready"])
        self.assertEqual(row["ml_eligibility"]["status"], "unresolved")

    def test_no_ordinary_prediction_or_verified_runtime_defect(self):
        for row in self.rows.values():
            ordinary = row["ordinary"]
            self.assertFalse(ordinary["ml_eligibility"]["prediction_authorized"])
            self.assertNotIn("ML_PREDICTION", ordinary["clinical"]["routes"])
            self.assertFalse(row["runtime_defect_verified"])

    def test_unrecognized_evidence_fails_investigation(self):
        altered = copy.deepcopy(self.rows["T012-V01-C01"]["ordinary"])
        altered["data_readiness"]["endpoint_status"] = "no_previous_event"
        with self.assertRaisesRegex(ValueError, "Unclassified discrepancy"):
            disposition("unresolved", altered)
