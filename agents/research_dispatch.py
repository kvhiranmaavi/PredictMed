"""Explicit, frozen, synthetic-only orchestration of the teammate's ML CLI.

A replay handoff is a software test, NOT clinical eligibility or a clinical route.
Ordinary Detection dispatch remains blocked. No model code is imported into
the Detection interpreter and no unverified pickle is opened here.
"""
import json
import math
import os
import shutil
import subprocess
import tempfile
from collections import Counter
from pathlib import Path

from agents.linked_replay import convert, digest, reconcile_scores, require, SOURCE_PATHS
from agents.detection.data_loader import read_json
from agents.detection.integration import DetectionService, synthetic_patient_bundle

LOCK = Path(__file__).resolve().parents[1]/"config/research_dispatch_lock.json"


def verified_copy(source, target, mapping):
    for relative, expected in mapping.items():
        path = source/relative
        require(path.is_file() and digest(path)==expected, "Unreviewed or missing file: "+relative)
        dest=target/relative
        dest.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(path,dest)
        require(digest(dest)==expected,"File changed during staging: "+relative)


def validate_replay_assessment(result):
    a=result["assessment"]
    require(result["research_only"] is True and result["prediction_dispatch_allowed"] is False,
            "Clinical authorization guard")
    require(a["patient_id"].startswith("SYN-REPLAY-B"),"Non-replay patient")
    require(a["prediction_eligibility"]["status"]=="unresolved"
        and set(a["prediction_eligibility"]["reason_codes"]) <= {
            "OBSERVATION_COMPATIBILITY_UNRESOLVED","CKD_VERIFICATION_REQUIRED"}
        and set(a["routes"]) <= {"DATA_QUALITY_REVIEW"}
        and a["clinical_assessment"]["acute_review_status"]=="not_established_in_available_records",
        "Replay safety exception; do not invoke the model")


def run(dataset, ml_root, models, ml_python, output, *, engine="langgraph", confirm_research=False, reference_scores=None):
    require(confirm_research is True,"Explicit synthetic research replay confirmation required")
    dataset,ml_root,models,ml_python,output=map(Path,(dataset,ml_root,models,ml_python,output))
    require(not output.exists(),"Choose a new output directory")
    require(ml_python.is_file(),"ML interpreter not found")
    lock=read_json(LOCK)
    require(digest(dataset/"manifest.json")==lock["dataset_manifest_sha256"],"Dataset release mismatch")
    with tempfile.TemporaryDirectory(prefix="predictmed-research-") as temp:
        work=Path(temp)
        # Stage exact pinned source, data and artifacts, not arbitrary modules from ML checkout.
        verified_copy(ml_root,work/"ml",lock["source_files"])
        verified_copy(models,work/"models",lock["model_files"])
        manifest=read_json(dataset/"manifest.json")
        verified_copy(dataset,work/"dataset",{"manifest.json":lock["dataset_manifest_sha256"],
                                               **{n:manifest[n] for n in SOURCE_PATHS}})
        bundle, crosswalk=convert(work/"dataset")
        service=DetectionService(engine=engine)
        records=[]
        for key, ref in sorted(crosswalk.items()):
            result=service.assess(dict(interface_version="detection-integration-v1",
                 request_id="research-dispatch-"+key,patient_id=ref["patient_id"],
                 as_of_at=ref["as_of_at"],trigger="manual",
                 patient_bundle=synthetic_patient_bundle(bundle,ref["patient_id"])))
            validate_replay_assessment(result)
            records.append({"member_key":key,"patient_id":ref["patient_id"],
                            "as_of":ref["prediction_date"],"detection":result})
        # All 12 members must pass the replay-only precondition before any invocation.
        command=[str(ml_python.absolute()),str(work/"ml/predict.py"),
                 "--synthetic","--models",str(work/"models"),
                 "--patients",str(work/"dataset"/SOURCE_PATHS[0]),
                 "--labs",str(work/"dataset"/SOURCE_PATHS[1]),
                 "--baseline",str(work/"dataset"/SOURCE_PATHS[2]),
                 "--output",str(work/"scores")]
        env=dict(os.environ)
        env.pop("PYTHONPATH",None)
        env.pop("PYTHONHOME",None)
        env["PYTHONNOUSERSITE"]="1"
        completed=subprocess.run(command,cwd=work/"ml",env=env,check=True,
                                 capture_output=True,text=True,timeout=180)
        scores=reconcile_scores(work/"scores/research_scores.csv",crosswalk)
        parity={"status":"not_requested"}
        if reference_scores is not None:
            ref_scores=reconcile_scores(reference_scores,crosswalk)
            mismatch=[]
            diffs=[]
            for key,score in scores.items():
                ref=ref_scores[key]
                a,b=score["research_risk_12m"],ref["research_risk_12m"]
                if a is not None and b is not None: diffs.append(abs(a-b))
                if score["model_eligibility"]!=ref["model_eligibility"] or (
                    (a is None)!=(b is None)) or (a is not None and b is not None
                    and not math.isclose(a,b,rel_tol=0,abs_tol=1e-9)):
                    mismatch.append(key)
            parity={"status":"matched" if not mismatch else "mismatch",
                    "compared":len(scores),"mismatched":mismatch,
                    "max_absolute_probability_difference":max(diffs,default=None)}
            require(not mismatch,"Independent replay parity mismatch: "+",".join(mismatch))
        for r in records:
            score=dict(scores[r["member_key"]])
            score["score_source"]="verified_ml_cli_invoked_in_this_research_run"
            r["research_model"]=score
            r["clinical_dispatch_authorized"]=False
        summary=dict(research_only=True,clinical_dispatch_authorized=False,
            mode="explicit_frozen_synthetic_replay",model_profile=lock["profile"],
            assessments=len(records),model_cli_invocations=1,submitted_fixture_members=len(records),
            clinical_dispatches=0,
            research_scored=sum(r["research_model"]["research_risk_12m"] is not None for r in records),
            model_status_counts=dict(Counter(r["research_model"]["model_eligibility"] for r in records)),
            detection_status_counts=dict(Counter(r["detection"]["assessment"]["prediction_eligibility"]["status"] for r in records)),
            independent_replay_parity=parity,model_artifact_hashes=lock["model_files"],dataset_manifest_sha256=lock["dataset_manifest_sha256"])
        output.mkdir(parents=True,exist_ok=False)
        for name,data in [("Research_Dispatch_Summary.json",summary),("Research_Dispatch_Details.json",records)]:
            (output/name).write_text(json.dumps(data,indent=2,allow_nan=False)+"\n")
        for name in ("research_scores.csv","timeline.csv","audit.csv"):
            shutil.copyfile(work/"scores"/name,output/name)
        (output/"ml_cli.log").write_text(completed.stdout)
    return summary
