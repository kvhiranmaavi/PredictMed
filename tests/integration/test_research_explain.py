import unittest
from unittest.mock import patch
from agents.research_explain import permutation_shapley, explain_fictional_demo
from run_predictmed_demo import run, assemble
from agents.detection.data_loader import DEFAULT_DATA, read_json
from agents.detection.integration import synthetic_patient_bundle


class ResearchExplanationTests(unittest.TestCase):
    def test_additivity_and_zero_unused_feature(self):
        result = permutation_shapley(lambda r: .1 + .2*r["a"] + .1*r["b"],
            {"a": 1, "b": 1, "unused": 42},
            [{"a": 0, "b": 0, "unused": 0}, {"a": 1, "b": 0, "unused": 0}])
        self.assertAlmostEqual(result["reference_mean_probability"], .2)
        self.assertAlmostEqual(result["contributions"]["a"], .1)
        self.assertAlmostEqual(result["contributions"]["b"], .1)
        self.assertEqual(result["contributions"]["unused"], 0)
        self.assertAlmostEqual(result["additivity_residual"], 0)

    def test_interaction_and_repeatability(self):
        def score(row):
            return row["a"] * row["b"]
        args = (score, {"a": 1, "b": 1}, [{"a": 0, "b": 0}])
        result = permutation_shapley(*args, permutations=256)
        self.assertEqual(result, permutation_shapley(*args, permutations=256))
        self.assertAlmostEqual(sum(result["contributions"].values()), 1)
        self.assertLess(abs(result["contributions"]["a"] - .5), .12)

    def test_invalid_inputs(self):
        for target, backgrounds in [({"a": 0}, [{"b": 1}]),
                                    ({"a": float("nan")}, [{"a": 1}]),
                                    ({"a": 1}, [])]:
            with self.assertRaises(ValueError):
                permutation_shapley(lambda _: .5, target, backgrounds)
        with self.assertRaises(ValueError):
            permutation_shapley(lambda _: 1.1, {"a": 1}, [{"a": 0}])

    def test_reference_equal_target(self):
        result = permutation_shapley(lambda r: r["a"], {"a": .3}, [{"a": .3}])
        self.assertEqual(result["contributions"], {"a": 0})
        self.assertEqual(result["unique_model_evaluations"], 1)


class FakeModel:
    def metadata(self):
        return {"artifact_status": "test_fixture"}
    def prepare(self, baseline, history):
        return {"age": baseline["age"], "last_egfr": history[-1]}, []
    def score_prepared_research(self, features):
        return {"research_only": True, "prediction_dispatch_allowed": False,
                "research_risk_12m": features["last_egfr"] / 100}


class DemoIsolationTests(unittest.TestCase):
    def test_explanation_not_patient_linked(self):
        result = explain_fictional_demo(FakeModel(), 2)
        self.assertIsNone(result["linked_detection_patient"])
        self.assertFalse(result["prediction_dispatch_allowed"])
        self.assertAlmostEqual(result["research_risk_12m"], .48)
        self.assertAlmostEqual(result["explanation"]["additivity_residual"], 0)

    def test_real_detection_service_and_isolated_demo(self):
        dataset = synthetic_patient_bundle(read_json(DEFAULT_DATA), "SYN-P00003")
        summary, batch, queue, demo = run(dataset, FakeModel(), "2026-12-22T23:59:00+05:30",
                                          480, 15, 2, "langgraph")
        self.assertEqual(summary["stage_b_patient_lane"]["assessments"], 1)
        self.assertEqual(batch["prediction_count"], 0)
        self.assertEqual(queue["prediction_count"], 0)
        self.assertIsNone(batch["assessment_results"][0]["prediction"]["risk_12m"])
        self.assertIsNone(demo["linked_detection_patient"])
        self.assertFalse(summary["clinical_dispatch_authorized"])

    def test_saved_batch_rejects_mismatched_model(self):
        dataset = synthetic_patient_bundle(read_json(DEFAULT_DATA), "SYN-P00003")
        _, batch, _, _ = run(dataset, FakeModel(), "2026-12-22T23:59:00+05:30",
                             480, 15, 2, "python")
        with patch.object(FakeModel, "metadata", return_value={"artifact_status": "changed"}):
            with self.assertRaises(ValueError):
                assemble(batch, FakeModel(), 480, 15, 2)

    def test_reject_nonresearch_before_demo_scoring(self):
        dataset = synthetic_patient_bundle(read_json(DEFAULT_DATA), "SYN-P00003")
        dataset["data_origin"] = "real"
        with patch("run_predictmed_demo.explain_fictional_demo", side_effect=AssertionError):
            with self.assertRaises(ValueError):
                run(dataset, FakeModel(), "2026-12-22T23:59:00+05:30", 480, 15, 2, "python")


if __name__ == "__main__":
    unittest.main()
