"""Versioned, automatic research selection for the pinned B replay cohort.

Clinical eligibility remains unresolved in the Detection response. Selection is
an additional synthetic-only software contract, not a clinical override.
"""
import csv
import json
import math
import os
import shutil
import subprocess
import tempfile
from collections import Counter
from pathlib import Path

from agents.detection.data_loader import read_json
from agents.detection.integration import DetectionService, synthetic_patient_bundle
from agents.detection_handoff import minus_months
from agents.linked_replay import (convert,digest,day,end_of_day,read_csv,require,reconcile_scores,SOURCE_PATHS)
from agents.research_dispatch import LOCK,verified_copy,validate_replay_assessment

ROOT=Path(__file__).resolve().parents[1]
PREFLIGHT=ROOT/"integration_tools"/"layer1_research_preflight.py"
CONTRACT=ROOT/"config"/"automatic_research_contract.json"


def write_rows(path, rows, columns):
    with path.open("w",newline="",encoding="utf-8") as f:
        writer=csv.DictWriter(f,fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def select_decision(detection, layer1, baseline_status):
    """Fail closed independently per member; no prediction probability used."""
    reasons=[]
    try:
        validate_replay_assessment(detection)
    except (ValueError,KeyError,TypeError):
        reasons.append("DETECTION_REVIEW_REQUIRED")
    if layer1["eligibility"]!="schedule_ready":
        reasons.append("LAYER1_"+layer1["eligibility"].upper())
    if baseline_status!="mapped_fixture_baseline":
        reasons.append("BASELINE_"+baseline_status.upper())
    if not reasons and (layer1["baseline_check"]!="passed"):
        reasons.append("LAYER1_BASELINE_CHECK_"+layer1["baseline_check"].upper())
    return {"status":"withheld" if reasons else "research_dispatch_ready",
            "reason_codes":reasons,"clinical_dispatch_authorized":False}


def parse_overrides(items):
    out={}
    for item in items:
        key,sep,value=item.partition("=")
        require(sep and key not in out,"Expected unique MEMBER=YYYY-MM-DD overrides")
        out[key]=day(value).isoformat()
    return out


def validate_preflight(path, crosswalk):
    rows=read_csv(path)
    require(len(rows)==len(crosswalk) and {r["member_key"] for r in rows}==set(crosswalk),
            "Layer 1 preflight scope mismatch")
    values={}
    for r in rows:
        require(r["as_of"]==crosswalk[r["member_key"]]["prediction_date"]
                and r["eligibility"] in ("schedule_ready","clinical_review","data_review","outside_scope",
                                          "insufficient_or_irregular_schedule")
                and r["baseline_check"] in ("passed","failed","not_checked"),
                "Unexpected Layer 1 preflight response")
        values[r["member_key"]]=r
    return values


def run(dataset,ml_root,models,ml_python,output,*,engine="langgraph",confirm_research=False,
        overrides=None,reference_scores=None):
    require(confirm_research is True,"Explicit synthetic research mode required")
    dataset,ml_root,models,ml_python,output=map(Path,(dataset,ml_root,models,ml_python,output))
    require(not output.exists(),"Choose a new output directory")
    require(ml_python.is_file(),"ML interpreter not found")
    lock=read_json(LOCK); contract=read_json(CONTRACT)
    require(digest(dataset/"manifest.json")==lock["dataset_manifest_sha256"],"Dataset release mismatch")
    require(contract["model_profile"]==lock["profile"],"Contract model mismatch")
    overrides=dict(overrides or {})
    with tempfile.TemporaryDirectory(prefix="predictmed-auto-") as td:
        work=Path(td)
        verified_copy(ml_root,work/"ml",lock["source_files"])
        verified_copy(models,work/"models",lock["model_files"])
        manifest=read_json(dataset/"manifest.json")
        verified_copy(dataset,work/"dataset",{"manifest.json":lock["dataset_manifest_sha256"],
                    **{n:manifest[n] for n in SOURCE_PATHS}})
        source=work/"dataset"
        bundle, original=convert(source)
        require(set(overrides)<=set(original),"Unknown cutoff override")
        crosswalk={}
        for key,ref in original.items():
            cutoff=overrides.get(key,ref["prediction_date"])
            require(day(cutoff)<=day(ref["prediction_date"]),"Cutoff cannot extend fixture landmark")
            crosswalk[key]={**ref,"prediction_date":cutoff,"as_of_at":end_of_day(cutoff)}
        raw_patients,raw_labs,raw_baselines=(read_csv(source/n) for n in SOURCE_PATHS)
        # Preserve exact model-native fields, only scope rows and cutoff.
        patients=[dict(p,prediction_date=crosswalk[p["member_key"]]["prediction_date"]) for p in raw_patients]
        labs=[r for r in raw_labs if day(r["collected_at"])<=day(crosswalk[r["member_key"]]["prediction_date"])
                     and day(r["available_at"])<=day(crosswalk[r["member_key"]]["prediction_date"])]
        baseline_states={}
        baselines=[]
        for row in raw_baselines:
            key=row["member_key"]
            # The fixture README binds baseline to original month 0. Not a
            # verified clinical timestamp: never remap it to a different anchor.
            original_anchor=minus_months(day(original[key]["prediction_date"]),12)
            current_anchor=minus_months(day(crosswalk[key]["prediction_date"]),12)
            if original_anchor!=current_anchor:
                baseline_states[key]="landmark_mismatch"
            else:
                baseline_states[key]="mapped_fixture_baseline"
                baselines.append(row)
        service=DetectionService(engine=engine)
        records=[]
        for key,ref in sorted(crosswalk.items()):
            result=service.assess(dict(interface_version="detection-integration-v1",
                  request_id="auto-research-"+key,patient_id=ref["patient_id"],
                  as_of_at=ref["as_of_at"],trigger="manual",
                  patient_bundle=synthetic_patient_bundle(bundle,ref["patient_id"])))
            records.append({"member_key":key,"patient_id":ref["patient_id"],"as_of":ref["prediction_date"],
                            "detection":result,"baseline_mapping":baseline_states[key]})
        env=dict(os.environ)
        for k in ("PYTHONPATH","PYTHONHOME"):env.pop(k,None)
        env["PYTHONNOUSERSITE"]="1"
        interpreter=str(ml_python.absolute())
        inputs=work/"inputs";inputs.mkdir()
        def save_inputs(keys, directory):
            directory.mkdir(exist_ok=True)
            paths=[]
            for name,rows,original_rows in (("patients",patients,raw_patients),("labs",labs,raw_labs),
                                                ("baseline",baselines,raw_baselines)):
                path=directory/(name+".csv")
                write_rows(path,[r for r in rows if r["member_key"] in keys],list(original_rows[0]))
                paths.append(path)
            return paths
        p,l,b=save_inputs(set(crosswalk),inputs)
        # The wrapper imports the unchanged, pinned model-owner prepare/baseline
        # functions in the ML environment. No model artifacts loaded in preflight.
        shutil.copyfile(PREFLIGHT,work/"ml"/"layer1_research_preflight.py")
        preflight=work/"preflight.csv"
        subprocess.run([interpreter,str(work/"ml"/"layer1_research_preflight.py"),
                        str(p),str(l),str(b),str(preflight)],cwd=work/"ml",env=env,
                       check=True,capture_output=True,text=True,timeout=180)
        decisions=validate_preflight(preflight,crosswalk)
        selected=set()
        for r in records:
            key=r["member_key"]
            r["layer1_readiness"]=decisions[key]
            r["research_dispatch_decision"]=select_decision(r["detection"],decisions[key],baseline_states[key])
            if r["research_dispatch_decision"]["status"]=="research_dispatch_ready":
                selected.add(key)
            r["research_model"]=None
        scores={}
        invocations=0
        if selected:
            p,l,b=save_inputs(selected,work/"eligible")
            subprocess.run([interpreter,str(work/"ml"/"predict.py"),"--synthetic",
                           "--models",str(work/"models"),"--patients",str(p),"--labs",str(l),
                           "--baseline",str(b),"--output",str(work/"scores")],
                           cwd=work/"ml",env=env,check=True,capture_output=True,text=True,timeout=180)
            invocations=1
            scores=reconcile_scores(work/"scores"/"research_scores.csv",{k:crosswalk[k] for k in selected})
        parity={"status":"not_requested"}
        if reference_scores is not None:
            expected=reconcile_scores(reference_scores,original)
            require(all(crosswalk[k]["prediction_date"]==original[k]["prediction_date"] for k in selected),
                    "Reference score cutoff mismatch")
            mismatches=[];differences=[]
            for key,score in scores.items():
                ref=expected[key]
                a,b=score["research_risk_12m"],ref["research_risk_12m"]
                if a is not None and b is not None:differences.append(abs(a-b))
                if score["model_eligibility"]!=ref["model_eligibility"] or (a is None)!=(b is None) or (
                    a is not None and b is not None and not math.isclose(a,b,rel_tol=0,abs_tol=1e-9)):
                    mismatches.append(key)
            require(not mismatches,"Research prediction parity mismatch")
            parity={"status":"matched" if selected else "no_eligible_cases","compared":len(selected),
                    "mismatched":mismatches,"max_absolute_probability_difference":max(differences,default=None)}
        for r in records:
            if r["member_key"] in selected:
                r["research_model"]=dict(scores[r["member_key"]],score_source="automatic_research_dispatch")
            r["clinical_dispatch_authorized"]=False
        summary={"research_only":True,"clinical_dispatch_authorized":False,
                 "contract":contract["contract_version"],"assessments":len(records),
                 "layer1_preflight_invocations":1,"model_cli_invocations":invocations,
                 "automatically_selected":len(selected),"withheld_before_model":len(records)-len(selected),
                 "research_scored":sum(s["research_risk_12m"] is not None for s in scores.values()),
                 "model_withheld_after_dispatch":sum(s["research_risk_12m"] is None for s in scores.values()),
                 "clinical_dispatches":0,"layer1_status_counts":dict(Counter(x["eligibility"] for x in decisions.values())),
                 "withheld_reason_counts":dict(Counter(reason for r in records for reason in r["research_dispatch_decision"]["reason_codes"])),
                 "independent_replay_parity":parity,"dataset_manifest_sha256":lock["dataset_manifest_sha256"],
                 "model_artifact_hashes":lock["model_files"],"preflight_sha256":digest(PREFLIGHT)}
        output.mkdir(parents=True,exist_ok=False)
        (output/"Automatic_Dispatch_Summary.json").write_text(json.dumps(summary,indent=2,allow_nan=False)+"\n")
        (output/"Automatic_Dispatch_Details.json").write_text(json.dumps(records,indent=2,allow_nan=False)+"\n")
        shutil.copyfile(preflight,output/"Layer1_Preflight.csv")
        if selected:
            for name in ("research_scores.csv","timeline.csv","audit.csv"):
                shutil.copyfile(work/"scores"/name,output/name)
        return summary
