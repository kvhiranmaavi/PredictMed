"""Independent, offline Stage A contract audit; never imported by runtime.

Exit 0: audit completed (not clinical approval). --strict exits 2 when
unresolved assertions remain. Exceptions and hard technical failures exit 1.
"""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict
from copy import deepcopy
from datetime import datetime, timedelta
import hashlib
import json
import os
from pathlib import Path

from agents.detection.data_loader import read_json, PatientDataLoader
from agents.detection.workflow import DetectionWorkflow
from agents.detection.ml_eligibility import EligibilityAdapter, EndpointTestEvidence
from agents.detection.routing import validate_detection_output
from agents.detection.assessment_journal import AssessmentJournal
from agents.detection.snapshot_builder import SnapshotBuilder

ROOT=Path(__file__).resolve().parents[2]
FILES={
    "input":("data/functional","PredictMed_Functional_Input.json"),
    "schema":("schemas","patient_dataset.schema.json"),
    "output_schema":("schemas","detection_output.schema.json"),
    "policy":("config","Policy_Profiles.json"),
    "ml_policy":("config","ml_policy.json"),
    "manifest":("data/test_fixtures","Scenario_Manifest.json"),
    "expected":("data/test_fixtures","Expected_Results.json"),
    "harness":("data/test_fixtures","Test_Harness.json"),
}

def paths(directory=None):
    return {k:(Path(directory)/f if directory else ROOT/folder/f) for k,(folder,f) in FILES.items()}

def unique(rows,key):
    result={r[key]:r for r in rows}
    if len(result)!=len(rows):raise ValueError("Duplicate reference: "+key)
    return result

def moment(s):return datetime.fromisoformat(s.replace("Z","+00:00"))

def mock_args(a,c):
    result={"synthetic_test_mode":True}
    if c is None:return result
    if c["patient_id"]!=a["patient_id"]:raise ValueError("Mock patient mismatch")
    result["mock_endpoint"]=EndpointTestEvidence(a["patient_id"],a["as_of_at"],c["prior_target_event"],
                c["target_definition_version"],c.get("prior_target_event_at"))
    if c.get("function_result"):
        reply=c["function_result"];version=c["eligibility_function_version"]
        result["adapter"]=EligibilityAdapter(version,lambda request:{**reply,
            "request_hash":request["request_hash"],"eligibility_function_version":version},"MOCK-RSF-v1",True)
    return result

def statuses(r,code):return {f["finding_id"] for f in r["clinical_assessment"]["findings"] if f["status"]==code}
def has(r,route):return route in r["routes"]

def t084_counterfactual(a, doc, paths, engine, actual, kwargs):
    """Isolate late-predecessor arrival at the same cutoff, using a test-only copy.

    Keep the predecessor present in the bundle to preserve the correction's
    explicit lineage, but move its receipt and availability after the cutoff.
    Never alter the canonical fixture or clinical rules.
    """
    pid=a["patient_id"]; cutoff=moment(a["as_of_at"])
    events={x["event_id"]:x for x in doc["tables"]["events"] if x["patient_id"]==pid}
    labs={x["event_id"]:x for x in doc["tables"]["lab_observations"] if x["patient_id"]==pid}
    candidates=[event for event in events.values() if event["event_id"] in labs
                and labs[event["event_id"]]["code"]=="SYN:EGFR"
                and event["version_id"]=="2" and event.get("supersedes_id")]
    if len(candidates)!=1:
        raise ValueError("T084 fixture must have one explicit eGFR correction")
    corrected=candidates[0]; old=events[corrected["supersedes_id"]]
    if (old["version_id"]!="1" or old["event_id"] not in labs
        or not moment(corrected["available_at"])<moment(old["available_at"])<=cutoff
        or moment(old["received_at"])>cutoff):
        raise ValueError("T084 fixture no longer represents the late-predecessor scenario")
    old_id=old["event_id"];new_id=corrected["event_id"]
    delayed=deepcopy(doc)
    after=(cutoff+timedelta(seconds=1)).isoformat()
    for table in ("events","lab_observations"):
        for row in delayed["tables"][table]:
            if row["event_id"]==old_id:
                row["received_at"]=row["available_at"]=after
    loader=PatientDataLoader(delayed,read_json(paths["schema"]))
    alternate=DetectionWorkflow(loader,policy_path=paths["policy"],ml_path=paths["ml_policy"],
                               output_schema=paths["output_schema"],engine=engine)
    counter=alternate.assess(pid,a["as_of_at"],a["policy_profile"],**kwargs)
    snapshot=alternate.builder.build(pid,a["as_of_at"])
    reason=snapshot["audit"]["excluded_event_reasons"].get(old_id)
    return {"predecessor_event_id":old_id,"correction_event_id":new_id,
            "counterfactual_cutoff":a["as_of_at"],"counterfactual_visibility":reason,
            "counterfactual_correction_selected":new_id in {r["event_id"] for r in snapshot["tables"]["lab_observations"]},
            "counterfactual_routes":counter["routes"],"same_assessment":counter==actual}


def lifecycle(a,e,out,by_ref,journals,builder,controls,*,t084_probe=None):
    """Check observable aspects only; never equate removal with clinical resolution."""
    ref=a["expected_output_ref"]; t=a["test_id"]; pos=a["checkpoint_order"]
    r=out[ref];prev=by_ref.get((a["variant_id"],pos-1));p=out.get(prev) if prev else None
    checks=[];pending=[];diagnostics={}
    def check(name,ok):checks.append({"assertion":name,"pass":bool(ok)})
    if not e["state_transition"]:return {"checks":checks,"unverified":pending}
    if t=="T007":
        check("screening route present at/after anniversary",has(r,"SCREENING_REVIEW"))
        if pos==2:check("screening not routed before anniversary",not has(p,"SCREENING_REVIEW"))
        if pos==3:check("same screening finding identity",bool(statuses(r,"INDICATED_ASSESSMENT_REVIEW")) and statuses(r,"INDICATED_ASSESSMENT_REVIEW")==statuses(p,"INDICATED_ASSESSMENT_REVIEW"))
    elif t=="T020":
        check("overdue route only after due day",has(r,"OVERDUE_TEST_REVIEW")== (pos==3))
        due=[f["due_at"] for f in r["clinical_assessment"]["findings"] if f["status"]=="DUE_DATE_CALCULATED"]
        check("requested due date preserved","2026-12-22" in due)
        if pos<3:check("next calendar boundary",r["next_reassessment_at"]==("2026-12-22T00:00:00+05:30" if pos==1 else "2026-12-23T00:00:00+05:30"))
        expected_status={1:"APPROACHING_DUE",2:"DUE_TODAY",3:"OVERDUE"}[pos]
        check("evaluated calendar boundary finding published",any(f["rule_id"]=="DET-MON-005" and f["status"]==expected_status for f in r["clinical_assessment"]["findings"]))
    elif t=="T021":
        check("overdue route after boundary",has(r,"OVERDUE_TEST_REVIEW") and not has(p,"OVERDUE_TEST_REVIEW"))
    elif t=="T065":
        check("same clinical evidence finding IDs",bool(statuses(r,"CLINICAL_EVIDENCE_REVIEW")) and statuses(r,"CLINICAL_EVIDENCE_REVIEW")==statuses(p,"CLINICAL_EVIDENCE_REVIEW"))
        check("reassessment adds no new observed finding",not any(x["transition"]=="observed" for x in journals[ref]["transitions"]))
        pending.append("Actual duplicate event ingestion remains backend responsibility; only journal and finding identity tested.")
    elif t=="T067":
        if pos==1:check("clinical review observed",has(r,"CLINICAL_REVIEW"))
        else:
            check("prior clinical route absent",not has(r,"CLINICAL_REVIEW"))
            disappeared=statuses(p,"CLINICAL_EVIDENCE_REVIEW")
            check("prior evidence marked for review rather than auto-closed",bool(disappeared) and disappeared<={x["finding_id"] for x in journals[ref]["transitions"] if x["transition"]=="not_observed_review"})
    elif t=="T069":
        if pos==1:check("existing order pending",has(r,"PENDING_TEST_FOLLOWUP"))
        else:
            check("pending and testing gap absent after fulfillment",not has(r,"PENDING_TEST_FOLLOWUP") and not has(r,"TESTING_GAP_REVIEW"))
            check("prior pending existed",has(p,"PENDING_TEST_FOLLOWUP"))
            pending.append("Clinical closure must be approved separately.")
    elif t=="T070":
        check("overdue route",has(r,"OVERDUE_TEST_REVIEW"))
        if pos==3:check("same nonempty overdue finding IDs",bool(statuses(r,"DRAFT_MONITORING_OVERDUE")) and statuses(r,"DRAFT_MONITORING_OVERDUE")==statuses(p,"DRAFT_MONITORING_OVERDUE"))
    elif t=="T075":
        check("alternative route with no new routine actions",has(r,"ALTERNATIVE_CARE_PATHWAY") and not set(r["routes"])&{"ML_PREDICTION","SCREENING_REVIEW","TESTING_GAP_REVIEW","OVERDUE_TEST_REVIEW","PENDING_TEST_FOLLOWUP"})
        pending.append("Separate prior work-item injection and transfer/archive not implemented.")
    elif t=="T084":
        s=builder.build(a["patient_id"],a["as_of_at"])
        rows=s["tables"]["lab_observations"]
        check("authoritative corrected value remains present",any(str(x["result_value"]) in {"78","78.0"} and s["selected_events"][x["event_id"]]["version_id"]=="2" for x in rows))
        check("superseded version not selected",not any(str(x["result_value"]) in {"48","48.0"} for x in rows))
        if pos==2:
            if t084_probe is None:
                raise ValueError("T084 requires a same-cutoff comparison")
            old_id=t084_probe["predecessor_event_id"]
            new_id=t084_probe["correction_event_id"]
            reason=s["audit"]["excluded_event_reasons"].get(old_id)
            prior=builder.build(a["patient_id"],p["as_of_at"])
            prior_reason=prior["audit"]["excluded_event_reasons"].get(old_id)
            # The legacy cross-date route comparison remains visible but is
            # not causal evidence of a version regression: calendar time also changes.
            diagnostics={"legacy_cross_checkpoint_route_equal":set(r["routes"])==set(p["routes"]),
                         "prior_routes":p["routes"],"current_routes":r["routes"],
                         "prior_predecessor_exclusion":prior_reason,
                         "current_predecessor_exclusion":reason,
                         "same_cutoff_probe":t084_probe,
                         "calendar_and_arrival_both_change_between_checkpoints":True}
            check("predecessor arrival alone leaves full assessment unchanged at fixed cutoff",
                  t084_probe["same_assessment"] and t084_probe["counterfactual_visibility"]=="not_yet_visible"
                  and t084_probe["counterfactual_correction_selected"]
                  and prior_reason=="not_yet_visible" and reason=="superseded"
                  and new_id in {row["event_id"] for row in rows}
                  and old_id not in {eid for f in r["clinical_assessment"]["findings"] for eid in f["evidence_refs"]})
            pending.append("Observation version selection and fixed-cutoff output identity are tested; full episode identity and durable ingestion audit require backend lifecycle.")
    elif t=="T085":
        check("new screening gap opens",has(r,"SCREENING_REVIEW") and has(r,"TESTING_GAP_REVIEW") and not has(p,"TESTING_GAP_REVIEW"))
        pending.append("Public finding contract does not explicitly identify test type.")
    elif t=="T086":
        if pos==1:check("testing gap before order",has(r,"TESTING_GAP_REVIEW") and not has(r,"PENDING_TEST_FOLLOWUP"))
        elif pos==2:check("existing order pending",has(r,"PENDING_TEST_FOLLOWUP"))
        else:
            check("no remaining testing gap or pending order route",not has(r,"TESTING_GAP_REVIEW") and not has(r,"PENDING_TEST_FOLLOWUP"))
            pending.append("Clinical task resolution not automated.")
    else:pending.append("No structured mapping for this transition.")
    return {"checks":checks,"unverified":pending,**({"diagnostics":diagnostics} if diagnostics else {})}

def run(directory=None,engine="langgraph"):
    p=paths(directory);doc=read_json(p["input"])
    manifests=unique(read_json(p["manifest"])["assessments"],"expected_output_ref")
    expected=unique(read_json(p["expected"])["expected_results"],"expected_output_ref")
    control=read_json(p["harness"])["test_controls_only"]
    mocks=unique([c for c in control if c["kind"]=="ML_TEST_DOUBLE"],"expected_output_ref")
    if set(manifests)!=set(expected) or not set(mocks)<=set(manifests):raise ValueError("Manifest/reference mismatch")
    events=unique(doc["tables"]["events"],"event_id")
    loader=PatientDataLoader.from_json(p["input"],p["schema"]);builder=SnapshotBuilder(loader)
    wf=DetectionWorkflow(loader,policy_path=p["policy"],ml_path=p["ml_policy"],output_schema=p["output_schema"],engine=engine)
    refs=sorted(manifests.values(),key=lambda a:(a["variant_id"],a["checkpoint_order"]))
    out={};rows=[];journals={};by_ref={(a["variant_id"],a["checkpoint_order"]):a["expected_output_ref"] for a in refs}
    journal=AssessmentJournal(output_schema=p["output_schema"])
    for a in refs:
        ref=a["expected_output_ref"];e=expected[ref]
        if any(a[k]!=e[k] for k in ("patient_id","as_of_at","test_id","variant_id")):raise ValueError("Checkpoint metadata mismatch "+ref)
        args=(a["patient_id"],a["as_of_at"],a["policy_profile"])
        kwargs=mock_args(a,mocks.get(ref));r=wf.assess(*args,**kwargs);out[ref]=r
        normal=wf.assess(*args); validate_detection_output(r,p["output_schema"]);validate_detection_output(normal,p["output_schema"])
        observed=set(r["routes"]);needed=set(e["required_routes"]);forbidden=set(e["forbidden_routes"])
        missing=sorted(needed-observed);prohibited=sorted(forbidden&observed);extra=sorted(observed-needed) if e["exact_route_union"] else []
        ca=r["clinical_assessment"];pred=r["prediction_eligibility"];expected_ml=e["ml_disposition"]
        categories={k:{"expected":v,"actual":ca[k]} for k,v in e["category_assertions"].items() if v is not None and ca[k]!=v}
        codes={f["rule_id"] for f in ca["findings"]};evidence={eid for f in ca["findings"] for eid in f["evidence_refs"]}
        unsafe=sorted(eid for eid in evidence if eid not in events or events[eid]["patient_id"]!=a["patient_id"] or moment(events[eid]["available_at"])>moment(a["as_of_at"]) or moment(events[eid]["received_at"])>moment(a["as_of_at"]))
        normal_status=normal["prediction_eligibility"]["status"];wanted=expected_ml["without_mock_status"]
        allowed=set(["pending","unresolved"]) if wanted=="pending_or_unresolved" else {wanted}
        normal_forbidden=sorted(set(normal["routes"])&set(expected_ml["without_mock_forbidden_routes"]))
        journals[ref]=journal.record(r)
        replay=journal.record(r)
        technical={"identity":all(r[k]==a[k] for k in ("patient_id","as_of_at","policy_profile")),
                   "deterministic_replay":wf.assess(*args,**kwargs)==r,
                   "journal_replay":replay["disposition"]=="replay",
                   "evidence_same_patient_and_visible":not unsafe,
                   "unique_finding_ids":len({f["finding_id"] for f in ca["findings"]})==len(ca["findings"]),
                   "ordinary_ml_blocked":"ML_PREDICTION" not in normal["routes"] and normal_status!="eligible",
                   "mock_route_explicit":("ML_PREDICTION" not in observed or (ref in mocks and bool(statuses(r,"MOCK_ELIGIBLE_ROUTE_TEST"))))}
        rows.append({"ref":ref,"test_id":a["test_id"],"patient_id":a["patient_id"],"policy_profile":a["policy_profile"],
            "actual_routes":r["routes"],"required_routes":e["required_routes"],"forbidden_routes":e["forbidden_routes"],
            "missing_routes":missing,"forbidden_present":prohibited,"extra_exact_routes":extra,"exact_route_union":e["exact_route_union"],
            "ml_expected":expected_ml["status"],"ml_actual":pred["status"],"ordinary_expected":wanted,"ordinary_actual":normal_status,
            "ordinary_status_match":normal_status in allowed,"ordinary_forbidden_routes":normal_forbidden,
            "expected_reason_codes":expected_ml["reason_codes"],"actual_reason_codes":pred["reason_codes"],
            "literal_reason_codes_missing":sorted(set(expected_ml["reason_codes"])-set(pred["reason_codes"])),
            "category_mismatches":categories,"catalog_rule_ids_missing":sorted(set(e["rule_ids"])-codes),
            "evidence_refs_not_in_oracle_ledger":sorted(evidence-set(e["visible_event_refs"])),
            "unsafe_evidence_refs":unsafe,"technical":technical,"schema_limitations":e["schema_limitations"],
            "clinical_assertions_for_review":e["clinical_assertions"],"additional_assertions_for_review":e["additional_assertions"],
            "validation_exceptions_for_review":e["validation_exceptions"],
            "state_transition":e["state_transition"],"journal_disposition":journals[ref]["disposition"]})
    for a,row in zip(refs,rows):
        probe=None
        if a["test_id"]=="T084" and a["checkpoint_order"]==2:
            probe=t084_counterfactual(a,doc,p,engine,out[row["ref"]],mock_args(a,mocks.get(row["ref"])))
        row["lifecycle"]=lifecycle(a,expected[row["ref"]],out,by_ref,journals,builder,control,t084_probe=probe)
    summary={"scenario_count":len({a["test_id"] for a in refs}),"patients":len({a["patient_id"] for a in refs}),"checkpoints":len(rows),
             "schema_valid":len(rows),"technical_all_pass":sum(all(r["technical"].values()) for r in rows),
             "route_predicates_pass":sum(not (r["missing_routes"] or r["forbidden_present"] or r["extra_exact_routes"]) for r in rows),
             "exact_route_union_required":sum(r["exact_route_union"] for r in rows),
             "fixture_ml_exact":sum(r["ml_actual"]==r["ml_expected"] for r in rows),
             "ordinary_ml_status_match":sum(r["ordinary_status_match"] for r in rows),
             "ordinary_forbidden_route_pass":sum(not r["ordinary_forbidden_routes"] for r in rows),
             "ordinary_ml_routes":sum(not r["technical"]["ordinary_ml_blocked"] for r in rows),
             "category_assertions_pass":sum(not r["category_mismatches"] for r in rows),
             "catalog_ids_all_present":sum(not r["catalog_rule_ids_missing"] for r in rows),
             "literal_reason_codes_all_present":sum(not r["literal_reason_codes_missing"] for r in rows),
             "oracle_evidence_subset":sum(not r["evidence_refs_not_in_oracle_ledger"] for r in rows),
             "schema_limited_checkpoints":sum(bool(r["schema_limitations"]) for r in rows),
             "lifecycle_checkpoints":sum(bool(r["state_transition"]) for r in rows),
             "lifecycle_checks":sum(len(r["lifecycle"]["checks"]) for r in rows),
             "lifecycle_checks_pass":sum(c["pass"] for r in rows for c in r["lifecycle"]["checks"]),
             "lifecycle_partial_checkpoints":sum(bool(r["lifecycle"]["unverified"]) for r in rows),
             "clinical_prose_review_checkpoints":sum(bool(r["clinical_assertions_for_review"] or r["additional_assertions_for_review"]) for r in rows)}
    return {"engine":engine,"decision":"NOT_FULLY_ACCEPTED_RESEARCH_PROTOTYPE","summary":summary,
            "input_sha256":{k:hashlib.sha256(v.read_bytes()).hexdigest() for k,v in p.items()},
            "ml_discrepancy_counts":[{"expected":k[0],"actual":k[1],"count":v} for k,v in sorted(Counter((r["ml_expected"],r["ml_actual"]) for r in rows if r["ml_expected"]!=r["ml_actual"]).items())],
            "checkpoints":rows}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--fixture-dir",default=os.getenv("PREDICTMED_STAGE_A_DIR"));p.add_argument("--engine",choices=["langgraph","python"],default="langgraph");p.add_argument("--output",type=Path,default=ROOT/"results"/"Detection_Acceptance.json");p.add_argument("--strict",action="store_true");args=p.parse_args()
    report=run(args.fixture_dir,args.engine);args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(report,indent=2)+"\n")
    print(json.dumps({"decision":report["decision"],**report["summary"]},indent=2))
    if report["summary"]["technical_all_pass"]!=report["summary"]["checkpoints"]:return 1
    return 2 if args.strict else 0

if __name__=="__main__":raise SystemExit(main())
