"""Fail-closed bridge to the model owner's eligibility function.

Stage A policy is provisional. This module cannot train, predict, or authorize
a real ML route under that policy. Mock decisions are isolated test-only data.
"""
from __future__ import annotations
from dataclasses import dataclass
from datetime import date
from collections import defaultdict
import copy
import hashlib
import json
from pathlib import Path
from typing import Callable
from zoneinfo import ZoneInfo

from .data_loader import ROOT,read_json
from .data_validator import number
from .snapshot_builder import timestamp
from .testing_assessment import add_months,local_day

POLICY_PATH=ROOT/"config"/"ml_policy.json"


@dataclass(frozen=True)
class MLPolicy:
    status:str
    model_type:str
    historical_months:int
    relative_months:tuple
    minimum_distinct:int
    horizon_months:int
    predictor_count:int
    window_tolerance_days:int|None
    feature_manifest:object
    missing_policy:object
    target_version:str|None
    eligibility_version:str|None
    clinical_policy_status:str

    @property
    def real_contract_ready(self):
        # This is an integration guard, not clinical approval. Other statuses
        # cannot activate production. Owner must finalize schema/version first.
        return (self.status=="approved" and self.clinical_policy_status=="approved"
                and isinstance(self.feature_manifest,(list,tuple)) and len(self.feature_manifest)==self.predictor_count
                and all(isinstance(x,str) and x for x in self.feature_manifest)
                and len(set(self.feature_manifest))==self.predictor_count
                and isinstance(self.missing_policy,dict) and set(self.missing_policy)==set(self.feature_manifest)
                and all(self.missing_policy[x] is not None for x in self.feature_manifest)
                and bool(self.target_version) and bool(self.eligibility_version)
                and self.window_tolerance_days==0)


def load_ml_policy(path:str|Path=POLICY_PATH):
    p=read_json(path)
    # Only the supplied 0/6/12 exact-date research contract is implemented.
    if p.get("historical_months")!=12 or p.get("required_relative_months")!=[0,6,12] or p.get("minimum_distinct_valid_egfr")!=3 or p.get("prediction_horizon_months")!=12 or p.get("engineered_predictor_count")!=37 or p.get("model_type")!="RSF":
        raise ValueError("Unsupported ML research contract; owner adapter revision required")
    if p.get("window_tolerance_days") not in (None,0):raise ValueError("Nonzero tolerance not implemented or validated")
    for key in ("missing_uacr_alone_blocks_prediction","missing_historical_creatinine_alone_blocks_prediction","missing_medication_start_alone_blocks_prediction"):
        if p.get(key) is not False:raise ValueError("Unexpected mandatory data policy; reconcile with model owner")
    return MLPolicy(p["status"],p["model_type"],12,(0,6,12),3,12,37,p["window_tolerance_days"],
                    p.get("required_feature_manifest"),p.get("per_feature_missing_policy"),p.get("target_definition_version"),
                    p.get("eligibility_function_version"),p["clinical_policy_status"])


@dataclass(frozen=True)
class EndpointTestEvidence:
    """Explicitly supplied by the TEST harness; never read by runtime."""
    patient_id:str
    as_of_at:str
    prior_target_event:bool|None
    target_version:str
    prior_target_event_at:str|None=None


@dataclass(frozen=True)
class EligibilityAdapter:
    """Versioned owner callable. Function must return a matching request hash
    and status eligible/not_eligible/pending. No prediction outputs accepted.
    """
    version:str
    function:Callable[[dict],dict]
    model_version:str|None=None
    mock_only:bool=False


def canonical_hash(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False).encode()).hexdigest()


def evaluate_ml_eligibility(snapshot,screening,monitoring,clinical,policy:MLPolicy,*,
                            adapter:EligibilityAdapter|None=None,synthetic_test_mode=False,
                            mock_endpoint:EndpointTestEvidence|None=None):
    for item in (screening,monitoring,clinical):
        if item["patient_id"]!=snapshot["patient_id"] or item["as_of_at"]!=snapshot["as_of_at"] or item["policy_profile"]!=screening["policy_profile"]:
            raise ValueError("Eligibility input mismatch")
    pid=snapshot["patient_id"];asof=snapshot["as_of_at"]
    if synthetic_test_mode and not pid.startswith("SYN-"):raise ValueError("Synthetic test mode requires synthetic fixture identifier")
    if mock_endpoint is not None and not synthetic_test_mode:raise ValueError("Mock endpoint is test-only")
    if adapter is not None and adapter.mock_only and not synthetic_test_mode:raise ValueError("Mock adapter is test-only")
    if synthetic_test_mode and adapter is not None and not adapter.mock_only:raise ValueError("Real adapter cannot run in synthetic test mode")
    if mock_endpoint is not None and (mock_endpoint.patient_id!=pid or mock_endpoint.as_of_at!=asof or not mock_endpoint.target_version.startswith("MOCK-")):
        raise ValueError("Mock endpoint does not match assessment")
    tz=ZoneInfo(snapshot["patient"]["care_timezone"]);today=timestamp(asof).astimezone(tz).date()
    tables=snapshot["tables"];contexts=tables["clinical_contexts"];context_by_id={r["event_id"]:r for r in contexts}
    dates={month:add_months(today,month-policy.historical_months) for month in policy.relative_months}
    start=dates[0];groups=defaultdict(dict);excluded=[];uncertain_history=False
    events=snapshot["selected_events"]
    for r in tables["lab_observations"]+snapshot.get("review_tables",{}).get("lab_observations",[]):
        if r["code"]!="SYN:EGFR":continue
        d=local_day(r.get("effective_at"),tz)
        if d is None or not start<=d<=today:continue
        eid=r["event_id"]
        if snapshot["observation_states"].get(eid)!="accepted" or eid not in events:
            excluded.append({"event_id":eid,"reason":"NOT_EXACT_ACCEPTED"})
            if d in dates.values():uncertain_history=True
            continue
        v=number(r.get("result_value"))
        method=r.get("egfr_equation")
        linked=[context_by_id.get(k) for k in (r.get("context_refs") or [])]
        if v is None or v<=0 or r.get("comparator") not in {"eq","="} or method!="CKD_EPI_2021_cr" or r.get("gfr_indexing")!="indexed_1.73m2" or not r.get("specimen_id") or any(c is None or c.get("factor_status") is not False or c.get("gfr_stability")!="stable" or c.get("akd_aki_status") in {"active_suspected","documented","unknown"} for c in linked):
            excluded.append({"event_id":eid,"reason":"METHOD_CONTEXT_OR_VALUE_UNRESOLVED"})
            if d in dates.values():uncertain_history=True
            continue
        # Deduplicate same specimen on the same date; conflicts already
        # quarantined upstream. Distinct specimens on same date are not 3 points.
        groups[d].setdefault(r["specimen_id"],[]).append(r)
    points=[]
    for month,d in dates.items():
        entries=groups.get(d,{})
        candidates=[]
        for specimen,rows in sorted(entries.items()):
            values={number(r["result_value"]) for r in rows}
            if len(values)!=1:uncertain_history=True;continue
            candidates.append({"specimen_id":specimen,"event_ids":sorted(r["event_id"] for r in rows),
                               "value":str(next(iter(values))),"unit":rows[0]["raw_unit"],"method":rows[0]["egfr_equation"]})
        points.append({"relative_month":month,"required_date":d.isoformat(),"candidates":candidates})
    missing=[p["relative_month"] for p in points if not p["candidates"]]
    ambiguous=[p["relative_month"] for p in points if len(p["candidates"])>1]
    if ambiguous or uncertain_history:history="unresolved"
    elif len(groups)<policy.minimum_distinct or missing:history="insufficient_history"
    else:history="candidate_history"
    reasons=[];findings=[];status="pending";function_version=None;model_version=None;request_hash=None;mock_result=False
    def mark(rule,code,refs=()):
        if code not in reasons:reasons.append(code)
        f={"rule_id":rule,"code":code,"event_ids":sorted(set(refs))}
        if f not in findings:findings.append(f)

    history_ids=[eid for p in points for c in p["candidates"] for eid in c["event_ids"]]
    if history=="insufficient_history":
        mark("DET-ML-002","INSUFFICIENT_DISTINCT_HISTORY" if len(groups)<3 else "EXACT_REQUIRED_POINT_MISSING",history_ids)
    elif history=="unresolved":mark("DET-ML-002","OBSERVATION_COMPATIBILITY_UNRESOLVED",history_ids+[r["event_id"] for r in excluded])
    else:mark("DET-ML-002","CANDIDATE_HISTORY",history_ids)

    # Active status and clinical safety are independent of lab quantity.
    dead=snapshot["patient"].get("deceased_status")
    enrollments=tables["enrollments"]
    active=[r for r in enrollments if r.get("status")=="active" and (local_day(r.get("start_at"),tz) or date.max)<=today and (r.get("end_at") is None or (local_day(r["end_at"],tz) or date.min)>=today)]
    inactive=[r for r in enrollments if r.get("status") in {"disenrolled","inactive","ended"} and (local_day(r.get("end_at"),tz) or date.max)<=today]
    special=set(screening["review_reasons"])&{"PREGNANCY_REVIEW","DIALYSIS_REVIEW","TRANSPLANT_REVIEW","CONSERVATIVE_CARE_REVIEW","ACUTE_CONTEXT_REVIEW"}
    ckd_status=clinical["ckd_evidence_status"]
    confirmed=[r for r in tables["conditions"] if r["code"]=="SYN:CKD" and r["verification_status"]=="confirmed" and r["clinical_status"]=="active"]
    refuted=[r for r in tables["conditions"] if r["code"]=="SYN:CKD" and r["verification_status"]=="refuted"]
    # Endpoint facts are separate from GFR. Versioned negative history is
    # required; a null or missing fact never means no previous target event.
    endpoint_rows=tables.get("ml_contexts",[])
    endpoint=None;target_version=policy.target_version;endpoint_at=None;endpoint_refs=[]
    if synthetic_test_mode and mock_endpoint is not None:
        target_version=mock_endpoint.target_version;endpoint=mock_endpoint.prior_target_event;endpoint_at=mock_endpoint.prior_target_event_at
    elif target_version:
        matched=[r for r in endpoint_rows if r.get("target_definition_version")==target_version]
        vals={r.get("prior_target_event") for r in matched}
        if len(vals)==1:
            endpoint=next(iter(vals));endpoint_refs=[r["event_id"] for r in matched]
            if endpoint is True:
                ds={r.get("prior_target_event_at") for r in matched};endpoint_at=next(iter(ds)) if len(ds)==1 else None
    if endpoint is True:
        d=local_day(endpoint_at,tz)
        if d is None or d>today:endpoint=None;mark("DET-ML-001","PRIOR_ENDPOINT_TIME_UNRESOLVED",endpoint_refs)
    elif endpoint is not False:endpoint=None

    if dead is True or inactive:
        status="not_eligible";mark("DET-ML-001","CARE_INACTIVE",[r["event_id"] for r in inactive])
    elif screening["adult_status"]=="child":
        status="not_eligible";mark("DET-ML-001","ADULT_MODEL_NOT_APPLICABLE")
    elif special or clinical["possible_aki"] or clinical["urgent_review"] or monitoring["G"]=="G5":
        status="safety_hold";mark("DET-ML-001","CLINICAL_OR_SPECIAL_CONTEXT_HOLD")
    elif endpoint is True:
        status="not_eligible";mark("DET-ML-001","PRIOR_TARGET_EVENT",endpoint_refs)
    elif ckd_status!="DOCUMENTED_CONFIRMED_CKD":
        if (refuted and not confirmed) or ckd_status=="NO_EVIDENCE_IN_AVAILABLE_RECORDS":
            status="not_eligible";mark("DET-ML-001","NO_VERIFIED_EXISTING_CKD",[r["event_id"] for r in refuted])
        else:
            status="unresolved";mark("DET-ML-001","CKD_VERIFICATION_REQUIRED")
    elif screening["adult_status"]!="adult" or dead is not False or not active or not monitoring["stable_routine_scope"] or clinical["aki_evidence_status"]=="timing_unresolved":
        status="unresolved";mark("DET-ML-001","CARE_OR_STABILITY_PREREQUISITE_UNRESOLVED")
    elif history=="insufficient_history":
        status="insufficient_history"
    elif history=="unresolved":
        status="unresolved"
    elif endpoint is None:
        status="unresolved";mark("DET-ML-001","PRIOR_TARGET_EVENT_UNKNOWN",endpoint_refs)
    else:
        # The model-owner dependency is intentionally fail closed. Explicit
        # mock mode can exercise a hypothetical function without authorizing
        # a real prediction request.
        if not synthetic_test_mode and not policy.real_contract_ready:
            status="pending";mark("DET-ML-003","MODEL_OWNER_CONTRACT_PENDING")
        elif adapter is None:
            status="pending";mark("DET-ML-003","ELIGIBILITY_FUNCTION_UNAVAILABLE")
        elif (synthetic_test_mode and (not adapter.mock_only or not adapter.version.startswith("MOCK-"))) or (not synthetic_test_mode and (adapter.version!=policy.eligibility_version or not adapter.model_version)):
            status="pending";mark("DET-ML-003","ELIGIBILITY_FUNCTION_VERSION_UNRESOLVED")
        else:
            # No audit/excluded/review rows or test fixture metadata sent.
            # Only accepted as-of tables and their exact selected event envelopes.
            accepted_tables=copy.deepcopy(tables)
            refs={r["event_id"] for rows in accepted_tables.values() for r in rows}
            payload={"patient_id":pid,"as_of_at":asof,"patient":copy.deepcopy(snapshot["patient"]),
                     "tables":accepted_tables,"events":{k:copy.deepcopy(v) for k,v in events.items() if k in refs},
                     "required_points":copy.deepcopy(points),"target_definition_version":target_version,
                     "prior_target_event":False,"prediction_horizon_months":policy.horizon_months,
                     "eligibility_function_version":adapter.version,"mock_only":synthetic_test_mode}
            request_hash=canonical_hash(payload);payload["request_hash"]=request_hash
            function_version=adapter.version;model_version=adapter.model_version
            try:
                reply=adapter.function(copy.deepcopy(payload))
                if not isinstance(reply,dict) or reply.get("request_hash")!=request_hash or reply.get("eligibility_function_version")!=adapter.version or reply.get("status") not in {"eligible","not_eligible","pending"} or not isinstance(reply.get("reason"),str) or not reply["reason"].strip():
                    status="pending";mark("DET-ML-003","ELIGIBILITY_RESPONSE_INVALID")
                else:
                    status=reply["status"];mock_result=synthetic_test_mode
                    mark("DET-ML-003","MOCK_FUNCTION_"+status.upper() if synthetic_test_mode else "OWNER_FUNCTION_"+status.upper())
                    # Owner reason is not a clinical claim; retain as opaque text.
                    mark("DET-ML-003",reply["reason"])
            except Exception:
                status="pending";mark("DET-ML-003","ELIGIBILITY_FUNCTION_FAILED")
    # Preserve endpoint unknown as a dependency reason even when history is
    # independently insufficient; a clinical gap never changes the model rule.
    if endpoint is None and ckd_status=="DOCUMENTED_CONFIRMED_CKD":mark("DET-ML-001","PRIOR_TARGET_EVENT_UNKNOWN",endpoint_refs)
    result={"status":status,"reason_codes":reasons,"model_version":model_version,"eligibility_function_version":function_version,"valid_egfr_measurements":len(groups)}
    return {"patient_id":pid,"as_of_at":asof,"policy_profile":screening["policy_profile"],
            "prediction_eligibility":result,"history_status":history,"required_points":points,"missing_relative_months":missing,
            "ambiguous_relative_months":ambiguous,"excluded_history":excluded,"endpoint_status":"previous_event" if endpoint is True else "no_previous_event" if endpoint is False else "unknown",
            "clinical_approval":False,"model_contract_ready":policy.real_contract_ready,
            "mock_only":synthetic_test_mode,"mock_decision":mock_result,"request_hash":request_hash,
            "prediction_authorized":status=="eligible" and not synthetic_test_mode and policy.real_contract_ready,
            "mock_prediction_route_allowed":status=="eligible" and synthetic_test_mode and mock_result,
            "findings":findings}
