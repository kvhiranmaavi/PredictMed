"""Run Detection and reconcile its outcomes with an independent 12-case model replay."""
import argparse
import json
from collections import Counter
from pathlib import Path
from agents.linked_replay import convert, reconcile_scores
from agents.detection.integration import DetectionService, synthetic_patient_bundle


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--dataset",type=Path,required=True)
    p.add_argument("--scores",type=Path)
    p.add_argument("--output-dir",type=Path,required=True)
    p.add_argument("--engine",choices=["python","langgraph"],default="langgraph")
    a=p.parse_args()
    bundle, ids=convert(a.dataset)
    scores=reconcile_scores(a.scores,ids) if a.scores else {}
    service=DetectionService(engine=a.engine)
    records=[]
    for key, ref in sorted(ids.items()):
        pid=ref["patient_id"]
        result=service.assess(dict(interface_version="detection-integration-v1",
             request_id="linked-replay-"+key,patient_id=pid,as_of_at=ref["as_of_at"],
             trigger="manual",patient_bundle=synthetic_patient_bundle(bundle,pid)))
        records.append({"member_key":key,"patient_id":pid,"detection":result,
                        "independent_model_replay":scores.get(key)})
    summary={"research_only":True,"clinical_dispatch_authorized":False,
        "assessments":len(records),"detection_dispatches":0,
        "detection_eligibility":dict(Counter(r["detection"]["assessment"]["prediction_eligibility"]["status"] for r in records)),
        "independent_model_scores":sum(x["research_risk_12m"] is not None for x in scores.values()),
        "score_origin":"user-supplied independent replay CSV; no invocation by Detection" if a.scores else "not_supplied",
        "limitations":["Replay date-only availability is represented as UTC end-of-day; UTC is a fixture convention.",
           "Replay omission of result status is interpreted as final per the ML replay code.",
           "Specimen identifiers, enrollment, prior endpoint, verified diagnosis and clinical contexts are not inferred.",
           "JSN2009 values remain JSN2009, not CKD-EPI. Ordinary clinical dispatch remains blocked."]}
    a.output_dir.mkdir(parents=True,exist_ok=False)
    for name,obj in [("Canonical_Replay.json",bundle),("Replay_Comparison.json",records),("Replay_Summary.json",summary)]:
        (a.output_dir/name).write_text(json.dumps(obj,indent=2,allow_nan=False)+"\n")
    print(json.dumps(summary,indent=2))


if __name__=="__main__":
    main()
