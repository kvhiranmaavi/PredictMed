"""Pinned, synthetic Stage C research orchestration; never clinical dispatch."""
import json
import os
import shutil
import subprocess
import tempfile
from collections import Counter
from pathlib import Path

from agents.automatic_dispatch import write_rows,validate_preflight
from agents.detection.data_loader import PatientDataLoader,DEFAULT_SCHEMA,read_json
from agents.detection.integration import DetectionService,synthetic_patient_bundle
from agents.detection.snapshot_builder import SnapshotBuilder,timestamp
from agents.detection_handoff import handoff_rows,HANDOFF_FIELDS
from agents.linked_replay import digest,read_csv,require,reconcile_scores,day
from agents.research_dispatch import LOCK,verified_copy

ROOT=Path(__file__).resolve().parents[1]
CONTRACT=ROOT/"config/stage_c_research_contract.json"
PREFLIGHT=ROOT/"integration_tools/stage_c_layer1_preflight.py"
IDS={f"SYN-C-{n:04d}" for n in range(1,101)}
MODEL_NAMES=("patients","laboratory_results","baseline","clinical_events")
# Exact reviewed Stage C clinical policy output is unchanged. Research-only
# replay may coexist with nonacute chronic review; never suppress review routes.
LEGACY_REASONS={"OBSERVATION_COMPATIBILITY_UNRESOLVED","PRIOR_TARGET_EVENT_UNKNOWN"}
REVIEW_ROUTES={"CLINICAL_REVIEW","DATA_QUALITY_REVIEW"}
ALLOWED_REVIEW_FINDINGS={"REFERRAL_ADVANCED_GFR"}


def research_decision(result,snapshot,layer1,contract):
    a=result["assessment"];reasons=[]
    require(result["research_only"] is True and result["prediction_dispatch_allowed"] is False,
            "Clinical authorization guard")
    require(a["patient_id"] in IDS and snapshot["patient_id"]==a["patient_id"],"Stage C identity mismatch")
    legacy=a["prediction_eligibility"]; clinical=a["clinical_assessment"]
    if (legacy["status"]!="unresolved" or not set(legacy["reason_codes"])<=LEGACY_REASONS
        or not set(a["routes"])<=REVIEW_ROUTES
        or clinical["acute_review_status"]!="not_established_in_available_records"
        or clinical["ckd_status"]!="DOCUMENTED_CONFIRMED_CKD"):
        reasons.append("DETECTION_CONTEXT_OR_ELIGIBILITY_REVIEW")
    # Any new acute/other data-quality finding not in reviewed scope is held.
    findings=clinical["findings"]
    if any((f["rule_id"].startswith("DET-REV") and f["status"] not in ALLOWED_REVIEW_FINDINGS)
           or f["rule_id"].startswith("DET-DQ") for f in findings):
        reasons.append("DETECTION_ADDITIONAL_REVIEW")
    t=snapshot["tables"]
    ctx=t["clinical_contexts"]
    if (len(ctx)!=1 or ctx[0].get("gfr_stability")!="stable"
        or ctx[0].get("akd_aki_status")!="not_known"
        or ctx[0].get("dialysis_status")!="not_receiving"
        or ctx[0].get("transplant_status")!="not_recipient"
        or ctx[0].get("pregnancy_status") is not False
        or ctx[0].get("factor_status") is not False
        or ctx[0].get("urgent_flag") is not False):
        reasons.append("SPECIAL_OR_UNCERTAIN_CONTEXT")
    if snapshot["patient"].get("deceased_status") is not False:
        reasons.append("VITAL_STATUS_UNRESOLVED")
    ep=t["ml_contexts"]
    # This is an authored, explicitly unapproved fixture history assertion,
    # NOT the clinical model's signed endpoint eligibility contract.
    if (len(ep)!=1 or ep[0].get("prior_target_event") is not False
            or ep[0].get("target_definition_version")!=contract["fixture_endpoint_version"]):
        reasons.append("PRIOR_ENDPOINT_OR_PROVENANCE_REVIEW")
    if any(r.get("status") not in ("completed","revoked","entered_in_error") for r in t["test_orders"]):
        reasons.append("PENDING_ORDER_REVIEW")
    if any(r.get(field) and str(r[field])[:10]>contract["baseline_anchor"]
           for r in t["medications"] for field in ("start_at","end_at","dose_change_at")):
        reasons.append("POST_BASELINE_MEDICATION_CHANGE_REVIEW")
    if layer1["eligibility"]!="schedule_ready":
        reasons.append("LAYER1_"+layer1["eligibility"].upper())
    if layer1["baseline_check"]!="passed":
        reasons.append("LAYER1_BASELINE_"+layer1["baseline_check"].upper())
    return {"status":"withheld" if reasons else "research_dispatch_ready","reason_codes":sorted(set(reasons)),
            "clinical_dispatch_authorized":False,"clinical_review_retained":a["human_review_required"]}


def read_runtime(root,contract):
    require(digest(root/"manifest.json")==contract["dataset_manifest_sha256"],"Stage C release mismatch")
    require(digest(root/"canonical/patient_dataset.schema.json")==digest(DEFAULT_SCHEMA),
            "Canonical schema mismatch")
    bundle=read_json(root/"canonical/Stage_C_Canonical.json")
    require(bundle["data_origin"]=="synthetic","Synthetic records only")
    loader=PatientDataLoader(bundle);require(set(loader.patient_ids)==IDS,"Stage C scope mismatch")
    frames={name:read_csv(root/"model_input"/(name+".csv")) for name in MODEL_NAMES}
    for name,rows in frames.items():
        require(all(r["member_key"] in IDS and r["is_synthetic"]=="1" for r in rows),"Wrong model input scope: "+name)
    for n in ("patients","baseline"):
        require(len(frames[n])==100 and {r["member_key"] for r in frames[n]}==IDS,"Missing model member")
    cutoff=contract["cutoff"][:10]
    require(all(p["prediction_date"]==cutoff for p in frames["patients"]),"Wrong prediction landmark")
    # Pinned full input release contains delayed results; remove them before
    # any model preflight or scoring, rather than exposing future inputs.
    frames["laboratory_results"]=[r for r in frames["laboratory_results"] if
        day(r["collected_at"])<=day(cutoff) and day(r["available_at"])<=day(cutoff)]
    frames["clinical_events"]=[r for r in frames["clinical_events"] if
        day(r["event_date"])<=day(cutoff) and day(r["available_at"])<=day(cutoff)]
    return bundle,loader,frames


def assess(service,bundle,key,cutoff,trigger="manual",event_id=None):
    req=dict(interface_version="detection-integration-v1",request_id="stage-c-"+key+"-"+("initial" if not event_id else event_id),
             patient_id=key,as_of_at=cutoff,trigger=trigger,patient_bundle=synthetic_patient_bundle(bundle,key))
    if event_id:req["trigger_event_id"]=event_id
    return service.assess(req)


def run(dataset,ml_root,models,ml_python,output,*,engine="langgraph",confirm_research=False):
    require(confirm_research is True,"Explicit synthetic research mode required")
    dataset,ml_root,models,ml_python,output=map(Path,(dataset,ml_root,models,ml_python,output))
    require(not output.exists(),"Choose a new output directory")
    require(ml_python.is_file(),"ML interpreter not found")
    contract=read_json(CONTRACT);lock=read_json(LOCK)
    require(contract["model_profile"]==lock["profile"],"Model profile mismatch")
    with tempfile.TemporaryDirectory(prefix="predictmed-stage-c-") as td:
        work=Path(td);source=work/"dataset"
        # Only runtime files are copied; no test_only file is read.
        verified_copy(dataset,source,{"manifest.json":contract["dataset_manifest_sha256"],**contract["runtime_files"]})
        verified_copy(ml_root,work/"ml",lock["source_files"])
        verified_copy(models,work/"models",lock["model_files"])
        bundle,loader,frames=read_runtime(source,contract)
        service=DetectionService(engine=engine);builder=SnapshotBuilder(loader)
        cutoff=contract["cutoff"];date_key=cutoff[:10]
        crosswalk={k:{"prediction_date":date_key,"patient_id":k} for k in IDS}
        records={}; snapshots={}
        for key in sorted(IDS):
            records[key]=assess(service,bundle,key,cutoff)
            snapshots[key]=builder.build(key,cutoff)
        env=dict(os.environ)
        env.pop("PYTHONPATH",None);env.pop("PYTHONHOME",None);env["PYTHONNOUSERSITE"]="1"
        interpreter=str(ml_python.absolute())
        def inputs(keys,directory):
            directory.mkdir()
            paths=[]
            for n in MODEL_NAMES:
                path=directory/(n+".csv");rows=frames[n]
                # All pinned tables have at least one visible source row;
                # selected cohort may have no clinical events.
                require(bool(rows),"Missing original visible source table: "+n)
                write_rows(path,[r for r in rows if r["member_key"] in keys],list(rows[0]))
                paths.append(path)
            return paths
        p,l,b,e=inputs(IDS,work/"all")
        shutil.copyfile(PREFLIGHT,work/"ml"/"stage_c_layer1_preflight.py")
        preflight=work/"preflight.csv"
        subprocess.run([interpreter,str(work/"ml"/"stage_c_layer1_preflight.py"),str(p),str(l),
                        str(b),str(e),str(preflight)],cwd=work/"ml",env=env,check=True,
                       capture_output=True,text=True,timeout=180)
        layer1=validate_preflight(preflight,crosswalk)
        decisions={k:research_decision(records[k],snapshots[k],layer1[k],contract) for k in sorted(IDS)}
        selected={k for k,d in decisions.items() if d["status"]=="research_dispatch_ready"}
        scores={};invocations=0
        if selected:
            p,l,b,e=inputs(selected,work/"selected")
            subprocess.run([interpreter,str(work/"ml"/"predict.py"),"--synthetic","--models",str(work/"models"),
                            "--patients",str(p),"--labs",str(l),"--baseline",str(b),"--events",str(e),
                            "--output",str(work/"scores")],cwd=work/"ml",env=env,
                           check=True,capture_output=True,text=True,timeout=180)
            invocations=1
            scores=reconcile_scores(work/"scores"/"research_scores.csv",{k:crosswalk[k] for k in selected})
            for score in scores.values():score["score_source"]="verified_stage_c_model_cli_invoked_in_this_run"
        # Chronological late-result replay is derived solely from the ledger.
        # No rescore at a shifted cutoff, because baseline landmark would change.
        replay=[]
        for key in sorted(IDS):
            late=[e for e in loader.records(key)["events"] if e["event_type"]=="lab_observations"
                  and timestamp(e["available_at"])>timestamp(cutoff)
                  and e["effective_at"][:10]<=date_key]
            if not late:continue
            latest=max(late,key=lambda r:timestamp(r["available_at"]))
            later=latest["available_at"]
            before=snapshots[key];after=builder.build(key,later)
            late_ids={e["event_id"] for e in late}
            require(not (late_ids & set(before["selected_events"])) and late_ids<=set(after["selected_events"]),
                    "Late event visibility failure")
            response=assess(service,bundle,key,later,"record_changed",latest["event_id"])
            replay.append({"member_key":key,"before_as_of":cutoff,"after_as_of":later,"newly_visible_event_ids":sorted(late_ids),
                         "before_assessment_id":records[key]["assessment"]["assessment_id"],"after_detection":response,
                         "model_reinvoked":False,"reason":"changed_landmark_not_mapped","clinical_dispatch_authorized":False})
        summary={"research_only":True,"clinical_dispatch_authorized":False,"contract":contract["contract_version"],
                "assessments":100,"layer1_preflight_invocations":1,"model_cli_invocations":invocations,
                "research_selected":len(selected),"withheld_before_model":100-len(selected),
                "research_scored":sum(v["research_risk_12m"] is not None for v in scores.values()),
                "withheld_after_model":sum(v["research_risk_12m"] is None for v in scores.values()),
                "clinical_dispatches":0,"layer1_status_counts":dict(Counter(v["eligibility"] for v in layer1.values())),
                "withheld_reason_counts":dict(Counter(r for d in decisions.values() for r in d["reason_codes"])),
                "reassessed_members":len(replay),"newly_visible_events":sum(len(r["newly_visible_event_ids"]) for r in replay),
                "dataset_manifest_sha256":contract["dataset_manifest_sha256"],"model_artifact_hashes":lock["model_files"]}
        # Publish only after all stages succeeded.
        output.mkdir(parents=True,exist_ok=False)
        details=[];eligibility=[];predictions=[];queue=[]
        for key in sorted(IDS):
            r=records[key];a=r["assessment"];d=decisions[key];s=scores.get(key)
            details.append({"member_key":key,"detection":r,"layer1":layer1[key],"research_decision":d,
                            "research_model":s,"clinical_dispatch_authorized":False})
            eligibility.append(dict(member_key=key,as_of=cutoff,assessment_id=a["assessment_id"],
                legacy_status=a["prediction_eligibility"]["status"],layer1_status=layer1[key]["eligibility"],
                baseline_check=layer1[key]["baseline_check"],research_status=d["status"],
                reasons=json.dumps(d["reason_codes"]),clinical_dispatch_authorized=False))
            predictions.append(dict(member_key=key,as_of=cutoff,assessment_id=a["assessment_id"],
                research_status=s["model_eligibility"] if s else "withheld_before_model",
                research_risk_12m=s["research_risk_12m"] if s else None,clinical_dispatch_authorized=False))
            queue.extend(handoff_rows(key,date_key,a))
        for name,value in (("Detection_Assessments.json",details),("Reassessment_Log.json",replay),("Integration_Summary.json",summary)):
            (output/name).write_text(json.dumps(value,indent=2,allow_nan=False)+"\n")
        for name,rows,fields in (("Eligibility_Decisions.csv",eligibility,list(eligibility[0])),
                                 ("Predictions.csv",predictions,list(predictions[0])),
                                 ("Review_Queue.csv",queue,HANDOFF_FIELDS)):
            write_rows(output/name,rows,fields)
        shutil.copyfile(preflight,output/"Layer1_Preflight.csv")
        if selected:shutil.copyfile(work/"scores"/"research_scores.csv",output/"model_research_scores.csv")
        return summary
