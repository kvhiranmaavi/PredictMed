"""Local file-based bridge demo. No HTTP server or clinical deployment."""
import argparse
import json
from pathlib import Path
from agents.detection.data_loader import DEFAULT_DATA, read_json
from agents.detection.integration import DetectionService, INTERFACE_VERSION, IntegrationError, synthetic_patient_bundle

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--patient",required=True)
    p.add_argument("--as-of",required=True)
    p.add_argument("--input",type=Path,default=DEFAULT_DATA)
    p.add_argument("--engine",choices=["python","langgraph"],default="python")
    p.add_argument("--trigger-event",help="Canonical event ID; if absent, runs manual assessment")
    p.add_argument("--output",type=Path,required=True)
    args=p.parse_args()
    try:
        request=dict(interface_version=INTERFACE_VERSION,request_id="local-demo",patient_id=args.patient,as_of_at=args.as_of,
                     trigger="record_changed" if args.trigger_event else "manual",
                     patient_bundle=synthetic_patient_bundle(read_json(args.input),args.patient))
        if args.trigger_event:request["trigger_event_id"]=args.trigger_event
        result=DetectionService(engine=args.engine).assess(request)
    except IntegrationError as exc:
        print(json.dumps(exc.as_dict()))
        return 1
    args.output.parent.mkdir(parents=True,exist_ok=True)
    tmp=args.output.with_suffix(args.output.suffix+".tmp")
    tmp.write_text(json.dumps(result,indent=2,allow_nan=False)+"\n")
    tmp.replace(args.output)
    print(json.dumps({k:result[k] for k in ("interface_version","request_id","engine","research_only","prediction_dispatch_allowed")},indent=2))
    print("Routes:",result["assessment"]["routes"])
    return 0

if __name__=="__main__":raise SystemExit(main())
