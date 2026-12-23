"""Single command for blocked patient workflow plus independent fictional model demo."""
import argparse
import json
from pathlib import Path
from agents.detection.data_loader import read_json
from agents.inference_adapter import ResearchModel
from agents.orchestrator import PredictMedOrchestrator
from agents.care_workflow import plan
from agents.research_explain import explain_fictional_demo


def write_json(path, value):
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n")
    temporary.replace(path)


def run(dataset, model, as_of, capacity, duration, permutations=32, engine="langgraph"):
    ids = [r["patient_id"] for r in dataset["tables"]["patients"]]
    batch = PredictMedOrchestrator(engine, model.metadata()).assess_dataset(dataset, ids, as_of)
    return assemble(batch, model, capacity, duration, permutations)


def assemble(batch, model, capacity, duration, permutations=32):
    queue = plan(batch, capacity, duration)
    # Reuse only an existing batch produced with the same frozen artifacts.
    expected = model.metadata()
    for row in batch["assessment_results"]:
        if row["prediction"]["artifact_metadata"] != expected:
            raise ValueError("Saved batch model metadata mismatch; rerun with --input and --model-root")
    # Explicitly independent lane: never uses a Detection patient or a queue entry.
    demonstration = explain_fictional_demo(model, permutations)
    summary = {
        "research_only": True, "clinical_dispatch_authorized": False,
        "stage_b_patient_lane": {
            "assessments": batch["assessment_count"], "review_queue": queue["review_queue_count"],
            "prediction_count": batch["prediction_count"], "allocation": queue["allocation_counts"],
            "eligibility": queue["readiness"]["eligibility"]},
        "independent_model_lane": {
            "demo_only": True, "linked_detection_patient": None,
            "research_risk_12m": demonstration["research_risk_12m"],
            "model_features": len(demonstration["prepared_features"]),
            "explanation_method": demonstration["explanation"]["method"],
            "reference_mean_probability": demonstration["explanation"]["reference_mean_probability"],
            "additivity_residual": demonstration["explanation"]["additivity_residual"]},
        "unresolved": ["model-owner approval and canonical-record mapping",
                       "clinically validated prioritization and clinical signoff",
                       "authenticated persistent backend and dashboard integration"],
    }
    return summary, batch, queue, demonstration


def main():
    p = argparse.ArgumentParser(description=__doc__)
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--input", type=Path)
    source.add_argument("--batch", type=Path, help="Reuse an existing verified orchestration output")
    p.add_argument("--model-root", type=Path, default=Path("."))
    p.add_argument("--as-of", help="Required when using --input")
    p.add_argument("--capacity-minutes", type=int, required=True)
    p.add_argument("--minutes-per-review", type=int, required=True)
    p.add_argument("--permutations", type=int, default=32)
    p.add_argument("--engine", choices=["python", "langgraph"], default="langgraph")
    p.add_argument("--output-dir", type=Path, required=True)
    a = p.parse_args()
    if not 1 <= a.permutations <= 256:
        p.error("--permutations must be within 1..256")
    model = ResearchModel(a.model_root)
    if a.input:
        if not a.as_of:
            p.error("--as-of is required with --input")
        summary, batch, queue, demo = run(read_json(a.input), model, a.as_of,
                                          a.capacity_minutes, a.minutes_per_review,
                                          a.permutations, a.engine)
    else:
        if a.as_of:
            p.error("--as-of cannot override saved batch timestamps")
        summary, batch, queue, demo = assemble(read_json(a.batch), model, a.capacity_minutes,
                                               a.minutes_per_review, a.permutations)
    a.output_dir.mkdir(parents=True, exist_ok=True)
    for name, result in [("Detection_Batch.json", batch), ("Care_Queue.json", queue),
                         ("Independent_Model_Explanation.json", demo), ("Demo_Summary.json", summary)]:
        write_json(a.output_dir / name, result)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
