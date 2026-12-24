"""Local research workflow; runs Detection and generates human-review proposals."""
import argparse
import json
from pathlib import Path
from agents.detection.data_loader import DEFAULT_DATA, read_json
from agents.inference_adapter import ResearchModel
from agents.orchestrator import PredictMedOrchestrator


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    targets = parser.add_mutually_exclusive_group(required=True)
    targets.add_argument("--patient")
    targets.add_argument("--all", action="store_true")
    parser.add_argument("--input", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--as-of", required=True)
    parser.add_argument("--engine", choices=["python", "langgraph"], default="langgraph")
    parser.add_argument("--model-root", type=Path, help="Optional verify artifacts, never dispatch")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    dataset = read_json(args.input)
    metadata = ResearchModel(args.model_root).metadata() if args.model_root else None
    ids = [r["patient_id"] for r in dataset["tables"]["patients"]] if args.all else [args.patient]
    result = PredictMedOrchestrator(args.engine, metadata).assess_dataset(dataset, ids, args.as_of)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    temp = args.output.with_suffix(args.output.suffix + ".tmp")
    temp.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
    temp.replace(args.output)
    print(json.dumps({k: result[k] for k in ("assessment_count", "review_queue_count", "prediction_count")}, indent=2))


if __name__ == "__main__":
    main()
