"""Synthetic S-workflow adapter and non-executing Detection handoff.

No test-only labels, model inference, equation conversion or clinical authorization.
"""
import calendar
import hashlib
import json
import math
from collections import defaultdict
from datetime import date
from pathlib import Path

from agents.linked_replay import day, end_of_day, digest, read_csv, require
from agents.detection.data_loader import DEFAULT_SCHEMA, PatientDataLoader, read_json
from agents.detection.routing import ACTIONS

ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / "config/detection_model_handoff.json"
FILES = ("patients", "laboratory_results", "diagnoses", "medications",
         "clinical_events", "lab_orders", "medical_claims", "pharmacy_claims",
         "care_plans", "encounters", "vitals", "social_determinants")
LAB_CODES = {"Cr":"SCR", "eGFR":"EGFR", "UACR":"UACR", "UPCR":"UPCR",
             "Hb":"HB", "Alb":"SERUM_ALBUMIN", "urine_albumin":"URINE_ALBUMIN",
             "urine_creatinine":"URINE_CREATININE"}
CONDITIONS = {"hypertension":"HTN", "diabetes":"DIABETES", "CVD":"CVD", "heart_failure":"HF"}
HANDOFF_FIELDS = ("case_id","member_key","as_of","gap_type","evidence_refs","proposed_action","status")


def finite(value):
    try:
        x = float(value)
        return x if math.isfinite(x) else None
    except (ValueError, TypeError):
        return None


def visible(when, cutoff):
    return bool(when) and day(when) <= day(cutoff)


def minus_months(value, n):
    m = value.year * 12 + value.month - 1 - n
    y, m = divmod(m, 12)
    return date(y, m+1, min(value.day, calendar.monthrange(y, m+1)[1]))


def load_workflow(root):
    root = Path(root)
    manifest = read_json(root / "manifest.json")
    sources = {}
    for name in FILES:
        rel = "simulation/"+name+".csv"
        require(manifest.get(rel)==digest(root/rel), "Source hash mismatch: "+rel)
        sources[name] = read_csv(root/rel)
        require(all(r["is_synthetic"]=="1" for r in sources[name]), "Synthetic only: "+rel)
    expected = {f"S{i:04d}" for i in range(1,121)}
    patients = sources["patients"]
    require(len(patients)==120 and {p["member_key"] for p in patients}==expected, "Expected S workflow only")
    grouped = {k:defaultdict(list) for k in expected}
    for name, rows in sources.items():
        for row in rows:
            require(row["member_key"] in expected, "Unknown workflow member")
            grouped[row["member_key"]][name].append(row)
    return grouped


def convert_case(key, sources):
    """As-of-only canonical bundle plus original visible source evidence."""
    p, = sources["patients"]
    require(p["member_key"]==key and p["sex"] in ("M","F"), "Invalid demographics")
    cutoff = p["prediction_date"]
    require(day(p["birth_date"]) < day(cutoff), "Invalid birth date")
    pid = "SYN-WORKFLOW-"+key
    tables = {n:[] for n in read_json(DEFAULT_SCHEMA)["properties"]["tables"]["required"]}
    tables["patients"].append(dict(patient_id=pid,birth_date=p["birth_date"],
        birth_date_precision="day",sex_for_equation={"M":"male","F":"female"}[p["sex"]],
        deceased_status=None,care_timezone="UTC",missing_reasons={"deceased_status":"unknown_not_documented"}))
    bundle = dict(schema_version="0.1.0-draft",data_origin="synthetic",
                  contract_status="provisional",tables=tables)
    evidence = defaultdict(list)
    event_sources = {}
    def emit(table, name, rid, effective, available, fields, raw):
        require(day(effective)<=day(available), "Invalid effective/available dates: "+name)
        eid = f"{pid}-{name}-{rid}"
        payload = dict(patient_id=pid, event_id=eid, **fields)
        if table!="clinical_observations":
            payload["missing_reasons"] = {k:"unknown_not_documented" for k,v in payload.items() if v is None}
        at = end_of_day(available)
        if table=="lab_observations":
            payload.update(received_at=at,available_at=at)
        hashed = {k:v for k,v in payload.items() if k not in ("event_id","received_at","available_at")}
        content_hash = hashlib.sha256(json.dumps(hashed,sort_keys=True,separators=(",",":"),
                                               ensure_ascii=False,allow_nan=False).encode()).hexdigest()
        tables[table].append(payload)
        tables["events"].append(dict(patient_id=pid,event_id=eid,event_type=table,
             source_id="SYN:WORKFLOW:"+name,resource_id=eid,version_id="1",supersedes_id=None,
             effective_at=effective,received_at=at,available_at=at,content_hash=content_hash,
             validation_state="accepted"))
        event_sources[eid] = {"source_table":name,"source_record":raw}
    def rows(name, effective, available=None):
        for r in sources[name]:
            a = r[available or effective]
            e = r[effective]
            if visible(a,cutoff) and visible(e,cutoff):
                yield r
    for i,r in enumerate(rows("laboratory_results","collected_at","available_at")):
        evidence["laboratory_results"].append(r)
        code = r["test_code"]
        if code not in LAB_CODES:  # other analytes go to Layer 1 source feed, not Detection rules
            continue
        raw_id = r["record_id"]+"-row"+str(i)
        # Local issuer + specimen namespace avoids conflating unrelated specimens.
        specimen = (r["lab_id"]+":"+r["specimen_id"]) if r["specimen_id"] else None
        unit, val = r["result_unit"], finite(r["result_value"])
        # Explicit dimension-preserving conversion into existing local validator units.
        if val is not None and code=="UPCR" and unit=="g/g":
            val,unit = val*1000,"mg/g"
        if val is not None and code=="urine_creatinine" and unit=="g/L":
            val,unit = val*100,"mg/dL"
        emit("lab_observations","laboratory_results",raw_id,r["collected_at"],r["available_at"],dict(
            observation_id=pid+"-L-"+raw_id,code="SYN:"+LAB_CODES[code],
            result_value=val,raw_unit=unit,comparator="eq",status=r["result_status"],
            specimen_id=specimen,specimen_type=r["specimen_type"] or "unknown",
            effective_at=r["collected_at"],time_precision="date",reported_or_derived="imported",
            quality_flags=[],egfr_equation=r["reported_equation"] or None,
            gfr_indexing="indexed_1.73m2" if code=="eGFR" else None,
            assay_method=r["assay"] or None,performing_lab=r["lab_id"] or None),r)
    for i,r in enumerate(rows("diagnoses","recorded_at")):
        evidence["diagnoses"].append(r)
        emit("conditions","diagnoses",str(i),r["recorded_at"],r["recorded_at"],dict(
             condition_id=pid+"-D-"+str(i),code="SYN:"+CONDITIONS[r["diagnosis"]],
             verification_status="unknown",clinical_status="unknown",recorded_at=r["recorded_at"],
             asserted_by=None,onset_at=None),r)
    for r in rows("medications","event_date","available_at"):
        evidence["medications"].append(r)
        # Source start/stop/change dates are retained; actual adherence unverified.
        event = r["event"]
        emit("medications","medications",r["event_id"],r["event_date"],r["available_at"],dict(
             medication_id=pid+"-"+r["medication_id"],drug_code="SYN:"+(
                 "RAASI" if r["drug_class"] in ("ACEi","ARB") else r["drug_class"]),
             status="stopped" if event=="stop" else "unknown",
             start_at=r["event_date"] if event in ("start","restart") else None,
             end_at=r["event_date"] if event=="stop" else None,
             dose_change_at=r["event_date"] if event=="dose_change" else None,chronic_use=None),r)
    for i,r in enumerate(rows("clinical_events","event_date","available_at")):
        evidence["clinical_events"].append(r)
        event = r["event_type"]
        # History is documented, but recovery/current treatment state is not verified.
        emit("clinical_contexts","clinical_events",str(i),r["event_date"],r["available_at"],dict(
             context_id=pid+"-C-"+str(i),clinician_assessment_at=r["event_date"],
             pregnancy_status=None,dialysis_status="unknown",
             transplant_status="recipient" if event=="transplant" else "unknown",
             akd_aki_status="documented" if event=="AKI" else "unknown",
             aki_onset_at=r["event_date"] if event=="AKI" else None,
             transplant_at=r["event_date"] if event=="transplant" else None),r)
    for r in rows("medical_claims","service_date","available_at"):
        # Do not imply a lab result or verified diagnosis from a claim.
        clean=dict(r)
        for field in ("admitted_at","discharged_at"):
            if not visible(clean[field],cutoff): clean[field]=""
        evidence["medical_claims"].append(clean)
        emit("claims","medical_claims",r["claim_id"],r["service_date"],r["available_at"],dict(
             claim_id=pid+"-"+r["claim_id"],service_code="SYN:CLAIM_"+r["service"].upper(),
             service_at=r["service_date"],adjudication_status="unknown",order_ref=None,result_ref=None),clean)
    for r in rows("lab_orders","ordered_at"):
        clean=dict(r)
        if not visible(clean["completed_at"],cutoff): clean["completed_at"]=""
        if not visible(clean["result_available_at"],cutoff):
            clean["result_available_at"]=clean["result_mg_g"]=""
        evidence["lab_orders"].append(clean)
        completed=clean["completed_at"] or None
        # Order due date is not proof of a booked appointment or signed clinical plan.
        emit("test_orders","lab_orders",r["order_id"],completed or r["ordered_at"],completed or r["ordered_at"],dict(
             order_id=pid+"-"+r["order_id"],test_code="SYN:"+LAB_CODES[r["test_code"]],
             status="completed" if completed else "active",intent="order",authored_at=r["ordered_at"],
             completed_at=completed,scheduled_at=None,requester_id=None),clean)
    for r in rows("care_plans","recommended_at"):
        clean=dict(r)
        if not visible(clean["decision_at"],cutoff):
            clean["decision_at"]=clean["decision"]=clean["modified_action"]=""
        # Generic "review repeat labs" is not a signed analyte-specific cadence.
        evidence["care_plans"].append(clean)
    for r in rows("pharmacy_claims","filled_at","available_at"):
        evidence["pharmacy_claims"].append(r)
    encounters={r["encounter_id"]:r for r in rows("encounters","visit_date")}
    for r in rows("vitals","available_at"):
        encounter=encounters.get(r["encounter_id"])
        if encounter is None: continue
        evidence["vitals"].append(r)
        v=finite(r["sbp"])
        if v is not None:
            emit("clinical_observations","vitals",r["encounter_id"],encounter["visit_date"],r["available_at"],dict(
                 observation_id=pid+"-V-"+r["encounter_id"],code="SYN:SBP",value=v,
                 unit="mm[Hg]",status="unknown",missing_reason=None),r)
    for i,r in enumerate(rows("social_determinants","recorded_at")):
        evidence["social_determinants"].append(r)
        emit("access_factors","social_determinants",str(i),r["recorded_at"],r["recorded_at"],dict(
            access_id=pid+"-A-"+str(i),access_barrier=r["access_barrier"] or None,
            patient_preference=r["preferred_contact"] or None),r)
    PatientDataLoader(bundle)
    return bundle, dict(evidence), event_sources


def model_input_availability(p, evidence):
    """Only observable raw input anchors; NOT a clone of Layer 1 or its eligibility."""
    end=day(p["prediction_date"])
    start=minus_months(end,12)
    anchors=(start,minus_months(start,-6),end)
    labs=evidence.get("laboratory_results",[])
    points=[]
    for at in anchors:
        candidates=[]
        for r in labs:
            if day(r["collected_at"])!=at or r["result_status"] not in ("final","corrected"): continue
            x=finite(r["result_value"])
            if x is None or x<=0: continue
            if r["test_code"]=="eGFR" and r["reported_equation"]=="JSN2009" and r["result_unit"] in ("mL/min/1.73m2","mL/min/{1.73_m2}"):
                candidates.append({"record_id":r["record_id"],"basis":"reported_JSN2009"})
            elif r["test_code"]=="Cr" and r["assay"] in ("IDMS","IDMS_simulated","IDMS_traceable") and r["result_unit"] in ("mg/dL","umol/L","mg/L"):
                candidates.append({"record_id":r["record_id"],"basis":"creatinine_for_layer1_JSN2009"})
        points.append({"date":at.isoformat(),"candidate_records":sorted(candidates,key=lambda c:c["record_id"])})
    flags=sorted({r["event_type"] for r in evidence.get("clinical_events",[])})
    age=start.year-day(p["birth_date"]).year-((start.month,start.day)<(day(p["birth_date"]).month,day(p["birth_date"]).day))
    if age<18: flags.append("underage_at_first_anchor")
    status=("context_review_required" if flags else "anchor_inputs_present" if all(x["candidate_records"] for x in points) else "anchor_inputs_missing")
    return {"profile":read_json(PROFILE)["profile"],"status":status,"anchors":points,
            "recorded_context_flags":flags,"layer1_validation_required":True,
            "baseline_feature_readiness":"not_evaluated","clinical_dispatch_authorized":False}


def handoff_rows(key, as_of, assessment):
    rows=[]
    for route in assessment["routes"]:
        if route=="NO_ACTION_REQUIRED": continue
        require(route!="ML_PREDICTION","Unexpected prediction route")
        refs=sorted({ref for f in assessment["clinical_assessment"]["findings"]
                     if f["rule_id"]=="DET-RT-001" and f["recommended_action"]==ACTIONS[route]
                     for ref in f["evidence_refs"]})
        rows.append(dict(case_id=assessment["assessment_id"]+"-"+route,member_key=key,
            as_of=as_of,gap_type=route,evidence_refs=json.dumps(refs,separators=(",",":")),
            proposed_action=ACTIONS[route],status="review_required"))
    return rows
