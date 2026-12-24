"""Plan and simulate review tracking on saved PredictMed research batches."""
import argparse
import json
from pathlib import Path
from agents.care_workflow import plan, record_review, link_reassessment


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("plan")
    p.add_argument("--input", required=True)
    p.add_argument("--capacity-minutes", type=int, required=True)
    p.add_argument("--minutes-per-review", type=int, required=True)
    r = sub.add_parser("review")
    r.add_argument("--input", required=True)
    r.add_argument("--patient-id", required=True)
    r.add_argument("--decision", choices=["approve_tracking", "reject", "request_revision"], required=True)
    r.add_argument("--reviewer", required=True)
    r.add_argument("--reviewed-at", required=True)
    r.add_argument("--note", required=True)
    s = sub.add_parser("reassess")
    s.add_argument("--input", required=True)
    s.add_argument("--batch", required=True)
    s.add_argument("--patient-id", required=True)
    for cmd in (p, r, s):
        cmd.add_argument("--output", required=True)
    args = parser.parse_args()
    data = json.loads(Path(args.input).read_text())
    if args.command == "plan":
        result = plan(data, args.capacity_minutes, args.minutes_per_review)
    elif args.command == "review":
        result = record_review(data, args.patient_id, args.decision, args.reviewer,
                               args.reviewed_at, args.note)
    else:
        result = link_reassessment(data, json.loads(Path(args.batch).read_text()), args.patient_id)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({k: v for k, v in result.items() if k != "tasks"}, indent=2))


if __name__ == "__main__":
    main()
