"""Run Detection on 120 synthetic S cases; export orchestrator review handoff."""
import argparse
import csv
import json
from collections import Counter
from pathlib import Path

from agents.detection_handoff import (load_workflow, convert_case, model_input_availability,
     handoff_rows, HANDOFF_FIELDS, PROFILE)
from agents.linked_replay import end_of_day
from agents.detection.data_loader import read_json
from agents.detection.integration import DetectionService


def run(dataset, output_dir, engine="langgraph"):
    grouped=load_workflow(dataset)
    if output_dir.exists():
        raise FileExistsError("Choose a new output directory")
    service=DetectionService(engine=engine)
    details=[]
    handoff=[]
    for key,sources in sorted(grouped.items()):
        p=sources["patients"][0]
        bundle,evidence,source_refs=convert_case(key,sources)
        pid=bundle["tables"]["patients"][0]["patient_id"]
        result=service.assess(dict(interface_version="detection-integration-v1",request_id="handoff-"+key,
            patient_id=pid,as_of_at=end_of_day(p["prediction_date"]),trigger="manual",patient_bundle=bundle))
        assessment=result["assessment"]
        rows=handoff_rows(key,p["prediction_date"],assessment)
        handoff.extend(rows)
        details.append(dict(member_key=key,as_of=p["prediction_date"],detection=result,
             legacy_eligibility_profile="provisional_37_feature_policy_not_latest_model",
             model_input_availability=model_input_availability(p,evidence),
             source_evidence=evidence,canonical_event_source_refs=source_refs))
    summary=dict(research_only=True,clinical_dispatch_authorized=False,model_invocations=0,
         engine=engine,assessments=len(details),handoff_rows=len(handoff),
         members_with_handoff=len({h["member_key"] for h in handoff}),
         detection_routes=dict(Counter(h["gap_type"] for h in handoff)),
         legacy_detection_eligibility=dict(Counter(d["detection"]["assessment"]["prediction_eligibility"]["status"] for d in details)),
         latest_model_input_availability=dict(Counter(d["model_input_availability"]["status"] for d in details)),
         model_profile=read_json(PROFILE))
    output_dir.mkdir(parents=True,exist_ok=False)
    for name,obj in (("Detection_Details.json",details),("Detection_Handoff_Summary.json",summary)):
        (output_dir/name).write_text(json.dumps(obj,indent=2,allow_nan=False)+"\n")
    with (output_dir/"detection_handoff.csv").open("w",newline="",encoding="utf-8") as f:
        w=csv.DictWriter(f,fieldnames=HANDOFF_FIELDS)
        w.writeheader()
        w.writerows(handoff)
    return summary


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--dataset",type=Path,required=True)
    p.add_argument("--output-dir",type=Path,required=True)
    p.add_argument("--engine",choices=("python","langgraph"),default="langgraph")
    a=p.parse_args()
    print(json.dumps(run(a.dataset,a.output_dir,a.engine),indent=2))


if __name__=="__main__":
    main()
