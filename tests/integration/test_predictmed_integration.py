"""Integration tests, using synthetic data and clearly separate model fixtures."""
import csv
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agents.detection.data_loader import DEFAULT_DATA, read_json
from agents.detection.integration import synthetic_patient_bundle
from agents.orchestrator import PredictMedOrchestrator
from agents.inference_adapter import ResearchModel, ROOT, BASELINE_COLUMNS

CUTOFF = "2026-12-22T23:59:59+05:30"
BASELINE = dict(zip(BASELINE_COLUMNS, [65, 1, 130, 24, 12, 4, 1.4, .3, 1, 0, 0, 1, 0, 0, 0]))


class ModelTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for path in ("models", "data/layer2", "docs"):
            (self.root/path).mkdir(parents=True)
        manifest = (ROOT/"docs/fields.csv").read_bytes()
        (self.root/"docs/fields.csv").write_bytes(manifest)
        rows = list(csv.DictReader(manifest.decode().splitlines()))
        self.names = [r["feature"] for r in rows]
        self.write("models/forest.json", {"features": self.names, "trees": [[[.2]]] * 400, "horizon_months": 12})
        self.write("models/report.json", {"features": 37, "train_rows": 629, "events": 67, "holdout_ids": 118, "parameters": {"n_estimators": 400}})
        self.write("data/layer2/lmm.json", {"fixed": [35, -1], "random_covariance": [[10, 0], [0, 5]],
                   "residual_variance": 1, "training_medians": {r["feature"]: float(r["fill_if_missing"] or 0) for r in rows}})

    def write(self, path, obj):
        (self.root/path).write_text(json.dumps(obj))

    def test_frozen_feature_engineering(self):
        model = ResearchModel(self.root)
        row, fills = model.prepare(BASELINE, [60, 55, 50])
        self.assertEqual(list(row), self.names)
        self.assertEqual(fills, [])
        self.assertEqual(row["egfr_change_12m"], -10)
        self.assertEqual(row["egfr_sd"], 5)
        self.assertAlmostEqual(model.score_prepared_research(row)["research_risk_12m"], .2)
        self.assertFalse(model.score_prepared_research(row)["prediction_dispatch_allowed"])

    def test_only_documented_missingness(self):
        model = ResearchModel(self.root)
        row, fills = model.prepare(dict(BASELINE, UPCR=None), [60, 55, 50])
        self.assertEqual(set(fills), {"baseline_upcr", "baseline_log1p_upcr"})
        self.assertEqual(row["baseline_upcr_missing"], 1)
        with self.assertRaises(ValueError):
            model.prepare(dict(BASELINE, diabetes=None), [60, 55, 50])

    def test_reject_incomplete_history_and_features(self):
        model = ResearchModel(self.root)
        with self.assertRaises(ValueError):
            model.prepare(BASELINE, [60, None, 50])
        with self.assertRaises(ValueError):
            model.score_prepared_research({"egfr_m0": 60})

    def test_reject_corrupt_forest(self):
        self.write("models/forest.json", {"features": self.names, "trees": [[[0, 1, 0, 0]]] * 400, "horizon_months": 12})
        with self.assertRaises(ValueError):
            ResearchModel(self.root)

    def test_reject_incompatible_manifest(self):
        self.write("models/forest.json", {"features": list(reversed(self.names)), "trees": [[[.2]]] * 400, "horizon_months": 12})
        with self.assertRaises(ValueError):
            ResearchModel(self.root)


class OrchestratorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dataset = read_json(DEFAULT_DATA)
        cls.bundle = synthetic_patient_bundle(cls.dataset, "SYN-P00003")
        cls.request = {"interface_version": "detection-integration-v1",
                       "request_id": "test", "patient_id": "SYN-P00003",
                       "as_of_at": CUTOFF, "trigger": "manual", "patient_bundle": cls.bundle}

    def test_engine_parity_and_gate(self):
        python = PredictMedOrchestrator("python").assess(self.request)
        graph = PredictMedOrchestrator("langgraph").assess(self.request)
        self.assertEqual(python["detection"]["assessment"], graph["detection"]["assessment"])
        self.assertEqual(python["reasoning"], graph["reasoning"])
        self.assertEqual(graph["prediction"]["status"], "blocked")
        self.assertIsNone(graph["prediction"]["risk_12m"])
        self.assertTrue(all(not task["executed"] for task in graph["follow_up_proposals"]))

    def test_orchestration_never_calls_scorer(self):
        with patch("agents.inference_adapter.ResearchModel.score_prepared_research",
                   side_effect=AssertionError("Must not call scorer")):
            result = PredictMedOrchestrator("langgraph", {"artifact_status": "structurally_verified"}).assess(self.request)
        self.assertFalse(result["prediction"]["dispatch_allowed"])
        self.assertEqual(result["prediction"]["artifact_metadata"]["artifact_status"], "structurally_verified")

    def test_batch_order_and_no_patient_loss(self):
        result = PredictMedOrchestrator("python").assess_dataset(
            self.dataset, ["SYN-P00003", "SYN-P00001"], CUTOFF)
        self.assertEqual(result["assessment_count"], 2)
        self.assertEqual(result["prediction_count"], 0)
        self.assertEqual({x["patient_id"] for x in result["assessment_results"]},
                         {"SYN-P00003", "SYN-P00001"})
        self.assertTrue(all(x["approval_status"] == "awaiting_human_review" for x in result["review_queue"]))

    def test_reject_duplicate_patient(self):
        with self.assertRaises(ValueError):
            PredictMedOrchestrator("python").assess_dataset(
                self.dataset, ["SYN-P00003", "SYN-P00003"], CUTOFF)
