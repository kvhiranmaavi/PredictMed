"""Stage B ID namespace regression, without requiring the bulk dataset in Git."""
import json
import unittest
from copy import deepcopy
from agents.detection.data_loader import DEFAULT_DATA, read_json
from agents.detection.integration import DetectionService, IntegrationError, synthetic_patient_bundle
from agents.orchestrator import PredictMedOrchestrator


class StageBNamespaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        original = synthetic_patient_bundle(read_json(DEFAULT_DATA), "SYN-P00003")
        # Synthetic namespace compatibility probe, not a new clinical scenario.
        cls.bundle = json.loads(json.dumps(original).replace("SYN-P00003", "PM-B-0001"))

    def request(self, **kw):
        return dict({"interface_version": "detection-integration-v1",
                     "request_id": "test-b", "patient_id": "PM-B-0001",
                     "as_of_at": "2026-12-22T23:59:00+05:30",
                     "trigger": "manual", "patient_bundle": deepcopy(self.bundle)}, **kw)

    def test_stage_b_single_patient_service(self):
        result = DetectionService(engine="langgraph").assess(self.request())
        self.assertEqual(result["assessment"]["patient_id"], "PM-B-0001")
        self.assertFalse(result["prediction_dispatch_allowed"])

    def test_stage_b_batch_workflow(self):
        result = PredictMedOrchestrator("langgraph").assess_dataset(
            self.bundle, ["PM-B-0001"], "2026-12-22T23:59:00+05:30")
        self.assertEqual(result["assessment_count"], 1)
        self.assertEqual(result["prediction_count"], 0)
        self.assertIsNone(result["assessment_results"][0]["prediction"]["risk_12m"])

    def test_fixture_helper_stage_b(self):
        self.assertEqual(synthetic_patient_bundle(self.bundle, "PM-B-0001"), self.bundle)

    def test_reject_unknown_namespace(self):
        with self.assertRaises(IntegrationError) as exc:
            DetectionService().assess(self.request(patient_id="PM-0001"))
        self.assertEqual(exc.exception.code, "INVALID_REQUEST")

    def test_real_bundle_still_blocked(self):
        request = self.request()
        request["patient_bundle"]["data_origin"] = "real"
        with self.assertRaises(IntegrationError) as exc:
            DetectionService().assess(request)
        self.assertEqual(exc.exception.code, "SYNTHETIC_ONLY")

    def test_scope_mismatch_still_blocked(self):
        with self.assertRaises(IntegrationError) as exc:
            DetectionService().assess(self.request(patient_id="PM-B-0002"))
        self.assertEqual(exc.exception.code, "PATIENT_SCOPE_MISMATCH")
