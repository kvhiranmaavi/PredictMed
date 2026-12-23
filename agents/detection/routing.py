"""Compose independent Detection Agent findings into the shared draft response.

No clinical priority ranking, automatic outreach, orders, referral or model
execution. The only ML route allowed without owner approval is explicitly
marked synthetic fixture routing, never an actual prediction authorization.
"""
from __future__ import annotations
from collections import defaultdict
from datetime import date,datetime,time,timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
import copy

from jsonschema import Draft202012Validator,FormatChecker
from .data_loader import ROOT,read_json
from .snapshot_builder import timestamp
from .ml_eligibility import canonical_hash

SCHEMA_PATH=ROOT/"schemas"/"detection_output.schema.json"
RULE_VERSION="detection-draft-phase10.1E-v1"
ROUTE_ORDER=("ML_PREDICTION","SCREENING_REVIEW","TESTING_GAP_REVIEW","OVERDUE_TEST_REVIEW",
             "PENDING_TEST_FOLLOWUP","INSUFFICIENT_HISTORY","CLINICAL_REVIEW","ALTERNATIVE_CARE_PATHWAY",
             "DATA_QUALITY_REVIEW","NO_ACTION_REQUIRED")
ACTIONS={
    "ML_PREDICTION":"Model owner: review the versioned eligibility handoff; no execution by Detection Agent.",
    "SCREENING_REVIEW":"Primary care team: review assessment indication and individual testing plan.",
    "TESTING_GAP_REVIEW":"Clinical team: reconcile missing or incomplete required results before deciding follow-up.",
    "OVERDUE_TEST_REVIEW":"Care team: review the draft due-date evidence and existing testing arrangements.",
    "PENDING_TEST_FOLLOWUP":"Care team/laboratory: reconcile the existing order or pending report; avoid duplicate requests.",
    "INSUFFICIENT_HISTORY":"Data/model team: review available historical records and model compatibility.",
    "CLINICAL_REVIEW":"Licensed clinician: review documented evidence and determine appropriate next steps.",
    "ALTERNATIVE_CARE_PATHWAY":"Responsible care team: review special or inactive care context and handover needs.",
    "DATA_QUALITY_REVIEW":"Data steward or responsible clinician: reconcile unresolved or invalid evidence.",
    "NO_ACTION_REQUIRED":"Record the assessed snapshot; no current action identified under draft rules.",
}


def validate_detection_output(output,schema_path=SCHEMA_PATH):
    schema=read_json(schema_path)
    Draft202012Validator(schema,format_checker=FormatChecker()).validate(output)


def compose_routing(snapshot,screening,testing,monitoring,clinical,ml,*,schema_path=SCHEMA_PATH,
                    synthetic_test_mode=False,approach_days=None):
    """Return exactly the shared JSON schema (no fixture labels or mock keys).

    The caller must explicitly opt into a synthetic mock route. Never dispatch
    a prediction solely based on this display response; check ML authorization.
    """
    pid=snapshot["patient_id"];asof=snapshot["as_of_at"];profile=screening["policy_profile"]
    for r in (screening,testing,monitoring,clinical,ml):
        if r["patient_id"]!=pid or r["as_of_at"]!=asof or r["policy_profile"]!=profile:raise ValueError("Routing input mismatch")
    if synthetic_test_mode and not pid.startswith("SYN-"):raise ValueError("Synthetic mock routing only")
    if not synthetic_test_mode and ml.get("mock_only"):raise ValueError("Mock eligibility cannot enter ordinary routing")
    if approach_days is not None and (type(approach_days) is not int or approach_days<0):raise ValueError("Invalid approaching window")
    visible=set(snapshot["selected_events"])|set(snapshot["review_events"])
    routes=set();entries={}
    # Stable per-patient/profile/rule/status/test key. Phase 8 will reconcile
    # open/reopened/resolved state. No timestamp/evidence in identity.
    def finding(rule,code,refs=(),test=None,due=None,action=None,missing=()):
        key=(rule,code,test or "")
        if key not in entries:
            fid="F-"+canonical_hash([pid,profile,rule,code,test or ""])[:24]
            entries[key]={"finding_id":fid,"rule_id":rule,"status":code,"evidence_refs":[],
                          "recommended_action":action or action_for_rule(rule,code),"due_at":due,"missing_reasons":[]}
        item=entries[key]
        item["evidence_refs"]=sorted(set(item["evidence_refs"])|(set(refs)&visible))
        item["missing_reasons"]=sorted(set(item["missing_reasons"])|set(missing))
        if due and not item["due_at"]:item["due_at"]=due
        return item

    def add(route,reason,refs=(),test=None,due=None,missing=()):
        routes.add(route);finding("DET-RT-001",reason,refs,test,due,ACTIONS[route],missing)

    def action_for_rule(rule,code):
        if rule.startswith("DET-ML"):return "Model/data owner: verify prerequisites and versioned eligibility contract."
        if rule.startswith("DET-SCR"):return ACTIONS["SCREENING_REVIEW"]
        if rule.startswith("DET-GAP"):return ACTIONS["TESTING_GAP_REVIEW"]
        if rule.startswith("DET-ORD"):return ACTIONS["PENDING_TEST_FOLLOWUP"]
        if rule.startswith("DET-MON"):return "Care team: review the draft monitoring evidence and applicable signed plan."
        if rule.startswith("DET-DQ"):return ACTIONS["DATA_QUALITY_REVIEW"]
        if rule.startswith("DET-CTX"):return ACTIONS["ALTERNATIVE_CARE_PATHWAY"]
        return ACTIONS["CLINICAL_REVIEW"]

    for f in screening["evidence"]:
        finding(f["rule_id"],f["code"],f["event_ids"])
    for source in (testing,monitoring,clinical,ml):
        for f in source["findings"]:
            finding(f["rule_id"],f["code"],f["event_ids"],f.get("test"))
    # Translate lower-level validation issue codes to the draft rule families.
    temporal={"INVALID_VISIBILITY_TIMESTAMP","INVALID_EVENT_CHRONOLOGY","INVALID_EFFECTIVE_TIME","FUTURE_EFFECTIVE_EVENT","ENVELOPE_TIME_MISMATCH","DEATH_STATUS_NOT_AS_OF"}
    version={"CYCLIC_VERSION_CHAIN","AMBIGUOUS_RESOURCE_VERSION","CONFLICTING_SPECIMEN_RESULTS","NONFINAL_RESULT"}
    quality=[]
    for f in snapshot["findings"]:
        code=f["code"]
        rule="DET-DQ-002" if code in temporal else "DET-DQ-003" if code in version else "DET-DQ-004" if code=="GFR_METHOD_LIMITATION" else "DET-DQ-001"
        finding(rule,code,f["event_ids"])
        # Preliminary status alone is not an invalid result; pending route
        # carries it. Invalid/rejected observations do require reconciliation.
        if code!="NONFINAL_RESULT" or any(snapshot["observation_states"].get(e)=="invalid" for e in f["event_ids"]):
            quality.append(code)
            add("DATA_QUALITY_REVIEW","DATA_QUALITY_"+code,f["event_ids"])

    pred=copy.deepcopy(ml["prediction_eligibility"]);status=pred["status"]
    reasons=set(pred["reason_codes"])
    inactive="CARE_INACTIVE" in reasons or snapshot["patient"].get("deceased_status") is True
    special=screening["pathway"]=="alternative_context_review" or screening["adult_status"]=="child"
    acute=clinical["possible_aki"] or "ACUTE_CONTEXT_REVIEW" in screening["review_reasons"]
    alternative=inactive or special or acute
    if inactive:
        finding("DET-CTX-001","CARE_INACTIVE",[],action=ACTIONS["ALTERNATIVE_CARE_PATHWAY"])
        add("ALTERNATIVE_CARE_PATHWAY","INACTIVE_HANDOVER_REVIEW")
    elif alternative:
        finding("DET-CTX-002","SPECIAL_OR_ACUTE_PATHWAY",[],action=ACTIONS["ALTERNATIVE_CARE_PATHWAY"])
        add("ALTERNATIVE_CARE_PATHWAY","SPECIAL_OR_ACUTE_PATHWAY")
    # Never route a mock or real prediction through inactive/acute/special care.
    allowed=(ml.get("prediction_authorized") is True and not ml.get("mock_only")) or (
        synthetic_test_mode and ml.get("mock_only") is True and ml.get("mock_prediction_route_allowed") is True)
    if allowed and status=="eligible" and not alternative and not clinical["urgent_review"]:
        add("ML_PREDICTION","MOCK_ELIGIBLE_ROUTE_TEST" if synthetic_test_mode else "VERSIONED_MODEL_OWNER_ELIGIBLE")
    elif status=="eligible":
        pred["status"]="safety_hold" if alternative or clinical["urgent_review"] else "pending"
        pred["reason_codes"].append("ROUTING_AUTHORIZATION_GUARD")
        add("DATA_QUALITY_REVIEW","ELIGIBILITY_AUTHORIZATION_GUARD")
    # Clinical review retained even if inactive: human handover, not new outreach.
    if clinical["clinical_review_needed"] or clinical["urgent_review"] or acute or "PREGNANCY_REVIEW" in screening["review_reasons"]:
        clinical_refs=[eid for f in clinical["findings"] for eid in f["event_ids"]]
        add("CLINICAL_REVIEW","CLINICAL_HANDOVER_REVIEW" if inactive else "URGENT_CLINICAL_REVIEW" if clinical["urgent_review"] else "CLINICAL_EVIDENCE_REVIEW",clinical_refs)
    if not inactive:
        # Monitoring is authoritative for schedule; testing owns raw gap and order evidence.
        gap_any=False;overdue_any=False
        for test,t in testing["tests"].items():
            mt=monitoring["routine_tasks"][test]
            refs=[eid for x in t["recorded_evidence"] for eid in x["event_ids"]]
            order_refs=[x["event_id"] for x in t["orders"]]
            if t["gap"]:
                gap_any=True;add("TESTING_GAP_REVIEW","REQUIRED_TEST_RESULT_GAP",refs,test)
            elif screening["pathway"]=="context_clarification" and not acute and t["indicated"] and not t["result_available"]:
                # Missing evidence remains a review need even if adult routine
                # testing rules cannot yet be applied (e.g. unknown age).
                add("TESTING_GAP_REVIEW","REQUIRED_EVIDENCE_CONTEXT_UNRESOLVED",refs,test)
            if mt["due_status"]=="overdue":
                overdue_any=True;add("OVERDUE_TEST_REVIEW","DRAFT_MONITORING_OVERDUE",mt["plan_event_ids"]+refs,test,mt["due_date"])
                if t["pending_followup"]:
                    add("TESTING_GAP_REVIEW","OVERDUE_RESULT_NOT_YET_AVAILABLE",refs,test,mt["due_date"])
            if t["pending_followup"] and (t["indicated"] or any(x["state"]=="result_pending" for x in t["orders"])):
                add("PENDING_TEST_FOLLOWUP","EXISTING_TEST_ORDER_FOLLOWUP",order_refs,test)
            if t["result_reconciliation_needed"]:
                add("DATA_QUALITY_REVIEW","RESULT_RECONCILIATION",t["claim_event_ids"]+order_refs+t["coverage_event_ids"],test)
        for task in monitoring["separate_tasks"]:
            if task["due_status"]=="overdue":
                add("OVERDUE_TEST_REVIEW","DRAFT_SEPARATE_TASK_OVERDUE",task["plan_event_ids"],task["task"],task["due_date"])
            add("CLINICAL_REVIEW","SEPARATE_CLINICIAN_TASK_REVIEW",task["plan_event_ids"],task["task"],task["due_date"])
        if screening["ordinary_screening_scope"] and screening["risk_indication"]=="indicated":
            needs_plan=any(t["indicated"] and monitoring["routine_tasks"][test]["due_status"]=="due_unknown" for test,t in testing["tests"].items())
            medication_review="MEDICATION_MONITORING_REVIEW" in screening["risk_reasons"]
            if gap_any or needs_plan or medication_review:
                add("SCREENING_REVIEW","INDICATED_ASSESSMENT_REVIEW",[eid for f in screening["evidence"] for eid in f["event_ids"]])
        if "DURATION_UNKNOWN" in screening["review_reasons"]:
            add("SCREENING_REVIEW","DIABETES_DURATION_REVIEW")
        if screening["risk_indication"]=="unknown":
            add("DATA_QUALITY_REVIEW","RISK_INDICATION_UNRESOLVED",missing=screening["review_reasons"])
        if set(screening["review_reasons"]) & {"AGE_UNKNOWN","SPECIAL_CONTEXT_UNKNOWN","UNCONFIRMED_RISK_CONDITION","DIABETES_TYPE_UNKNOWN_OR_CONFLICT","QUARANTINED_RISK_EVIDENCE","MEDICATION_EXPOSURE_UNCERTAIN"}:
            add("DATA_QUALITY_REVIEW","CLINICAL_CONTEXT_CLARIFICATION",missing=screening["review_reasons"])
        if clinical["ckd_evidence_status"]=="UNKNOWN_CKD_STATUS" and not acute:
            add("DATA_QUALITY_REVIEW","CKD_STATUS_UNRESOLVED")
        if clinical["aki_evidence_status"]=="timing_unresolved":
            add("DATA_QUALITY_REVIEW","ACUTE_TIMING_UNRESOLVED")
        if any(f["code"] in {"PLAN_RECONCILIATION","PLAN_CONFLICT_OR_UNVERIFIED","POST_AKI_PLAN_REVIEW"} for f in monitoring["findings"]):
            add("CLINICAL_REVIEW","MONITORING_PLAN_RECONCILIATION")
        if screening["documented_active_ckd"] and overdue_any and any(f["code"]=="CATEGORY_INCOMPLETE_PLAN_REVIEW" for f in monitoring["findings"]):
            add("CLINICAL_REVIEW","CKD_MONITORING_CATEGORY_REVIEW")
        if status=="insufficient_history":
            add("INSUFFICIENT_HISTORY","EXACT_MODEL_HISTORY_INSUFFICIENT",[eid for p in ml["required_points"] for c in p["candidates"] for eid in c["event_ids"]])
        elif status=="unresolved":
            add("DATA_QUALITY_REVIEW","ML_PREREQUISITE_UNRESOLVED",missing=pred["reason_codes"])
        elif status in {"pending","candidate"}:
            finding("DET-ML-003","ML_ELIGIBILITY_PENDING",action="Model owner: resolve the pending eligibility dependency; do not predict.")
        # No-action only when CKD assessment and risk history sufficient and
        # there is no candidate/unknown/pending/safety route.
        if not routes and pred["status"]=="not_eligible" and clinical["ckd_evidence_status"]=="NO_EVIDENCE_IN_AVAILABLE_RECORDS" and screening["risk_indication"]!="unknown" and not any(t["pending_followup"] for t in testing["tests"].values()) and not quality:
            add("NO_ACTION_REQUIRED","NO_CURRENT_ACTION_RECORDED")
        elif not routes and pred["status"] not in {"pending","candidate"}:
            add("DATA_QUALITY_REVIEW","ASSESSMENT_NOT_FULLY_RESOLVED")

    # Attach exact supported timing evidence to existing rule findings.
    for test,task in monitoring["routine_tasks"].items():
        if task["due_date"]:
            finding("DET-MON-004","DUE_DATE_CALCULATED",task["plan_event_ids"],test,task["due_date"])
    # Next known calendar transition, not an invented universal recall cadence.
    tz=ZoneInfo(snapshot["patient"]["care_timezone"]);current=timestamp(asof);today=current.astimezone(tz).date()
    next_dates=[]
    if not inactive:
        for task in list(monitoring["routine_tasks"].values())+monitoring["separate_tasks"]:
            if task.get("due_status") not in {"not_due","approaching_due","due_today"} or not task.get("due_date"):continue
            d=date.fromisoformat(task["due_date"])
            for candidate in ([d,d+timedelta(days=1)] + ([d-timedelta(days=approach_days)] if approach_days is not None else [])):
                if candidate>today:next_dates.append(candidate)
    next_at=datetime.combine(min(next_dates),time.min,tzinfo=tz).isoformat() if next_dates else None
    # Snapshot digest excludes audit (including knowledge of future IDs).
    # Explicit policy and output identity differentiate mock vs real assessment.
    digest=canonical_hash({k:snapshot[k] for k in ("patient_id","as_of_at","patient","tables","review_tables","observation_states","selected_events","review_events")})
    route_list=[r for r in ROUTE_ORDER if r in routes]
    assessment_id="A-"+canonical_hash([pid,asof,profile,RULE_VERSION,digest,pred,route_list,synthetic_test_mode])[:24]
    output={"assessment_id":assessment_id,"patient_id":pid,"as_of_at":asof,"policy_profile":profile,"rule_version":RULE_VERSION,"snapshot_hash":digest,
            "clinical_assessment":{"risk_indication":sorted(set(screening["risk_reasons"]+[screening["risk_indication"]])),
             "ckd_status":clinical["ckd_evidence_status"],"chronicity_status":clinical["chronicity_status"],"acute_review_status":"urgent_review" if clinical["urgent_review"] else clinical["aki_evidence_status"],
             "gfr_category":monitoring["G"],"albuminuria_category":monitoring["A"],
             "findings":sorted(entries.values(),key=lambda f:(f["rule_id"],f["finding_id"]))},
            "prediction_eligibility":pred,"routes":route_list,"human_review_required":route_list!=["NO_ACTION_REQUIRED"],"next_reassessment_at":next_at}
    validate_detection_output(output,schema_path)
    return output
