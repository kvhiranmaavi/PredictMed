"""Run the draft Detection Agent against a canonical synthetic input bundle."""
import argparse
from collections import Counter
import json
from pathlib import Path
from agents.detection.data_loader import DEFAULT_DATA, DEFAULT_SCHEMA
from agents.detection.routing import SCHEMA_PATH
from agents.detection.workflow import DetectionWorkflow, POLICY_PATH, ML_PATH
from agents.detection.assessment_journal import AssessmentJournal
from agents.detection.snapshot_builder import timestamp


def main():
    p = argparse.ArgumentParser(description=__doc__)
    targets = p.add_mutually_exclusive_group(required=True)
    targets.add_argument("--patient")
    targets.add_argument("--all", action="store_true")
    p.add_argument("--as-of", required=True, help="ISO-8601 timestamp with timezone")
    p.add_argument("--profile")
    p.add_argument("--engine", choices=["python", "langgraph"], default="python")
    p.add_argument("--input", type=Path, default=DEFAULT_DATA)
    p.add_argument("--schema", type=Path, default=DEFAULT_SCHEMA)
    p.add_argument("--output-schema", type=Path, default=SCHEMA_PATH)
    p.add_argument("--policy-profiles", type=Path, default=POLICY_PATH)
    p.add_argument("--ml-policy", type=Path, default=ML_PATH)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--journal", action="store_true", help="Optional synthetic-only in-memory journal (one run; no persistence)")
    args = p.parse_args()
    timestamp(args.as_of)
    wf = DetectionWorkflow.from_files(args.input, args.schema, policy_path=args.policy_profiles,
        ml_path=args.ml_policy, output_schema=args.output_schema, engine=args.engine)
    ids = wf.loader.patient_ids if args.all else [args.patient]
    results = [wf.assess(pid, args.as_of, args.profile) for pid in ids]
    if args.journal:
        if any(not r["patient_id"].startswith("SYN-") for r in results):
            p.error("Journal is synthetic-only")
        journal = AssessmentJournal(output_schema=args.output_schema)
        journal_counts = Counter(journal.record(r)["disposition"] for r in results)
        print("Journal:", dict(journal_counts))
    summary = {"engine": args.engine, "assessment_count": len(results),
        "routes": dict(Counter(route for r in results for route in r["routes"])),
        "eligibility": dict(Counter(r["prediction_eligibility"]["status"] for r in results))}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    tmp = args.output.with_suffix(args.output.suffix + ".tmp")
    tmp.write_text(json.dumps({"summary": summary, "assessment_results": results}, indent=2, allow_nan=False)+"\n")
    tmp.replace(args.output)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
