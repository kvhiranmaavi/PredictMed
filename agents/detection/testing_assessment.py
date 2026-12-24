"""Point-in-time testing evidence for the single Detection Agent.

Draft implementation of DET-SCR-005, DET-GAP-001..004, DET-ORD-001..003.
Clinical diagnosis, detailed monitoring plans, confirmation and routing are separate.
"""
from __future__ import annotations
from calendar import monthrange
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from zoneinfo import ZoneInfo

from .data_loader import ROOT, read_json
from .data_validator import number, FINAL
from .snapshot_builder import timestamp
from .screening import PAIR

POLICY_PATH=ROOT/"config"/"Policy_Profiles.json"
CODE={"eGFR":"SYN:EGFR","uACR":"SYN:UACR"}
PLAN_CODE={"eGFR":"GFR","uACR":"UACR"}
AUTHORIZED="SYN:AUTHORIZED_CLINICIAN"
CANCELLED={"revoked","cancelled","entered_in_error","rejected"}

@dataclass(frozen=True)
class TestingPolicy:
    profile: str
    version: str
    approach_days: int | None = None
    allow_coarse: bool = False
    mock_derivation: bool = False


def load_testing_policy(profile=None,path: str|Path=POLICY_PATH):
    doc=read_json(path);name=profile or doc["default_profile"]
    def resolve(key,chain=()):
        if key in chain or key not in doc["policies"]: raise ValueError("Invalid testing policy inheritance")
        p=doc["policies"][key]; base=p.get("base")
        return {**(resolve(base,chain+(key,)) if base else {}),**p}
    p=resolve(name)
    if p.get("clinical_approval") is not False: raise ValueError("Only draft testing profiles supported")
    lead=p.get("approaching_days")
    if lead is not None and (type(lead) is not int or lead<0): raise ValueError("Invalid approach days")
    return TestingPolicy(name,doc["version"],lead,
        p.get("trusted_reported_unknown_equation_coarse_screening_test_only") is True,
        p.get("mock_policy_approval_for_test_only") is True and p.get("derive_uacr_only_same_valid_urine_specimen") is True)


def local_day(value,tz):
    if not isinstance(value,str): return None
    try: return date.fromisoformat(value) if len(value)==10 else timestamp(value).astimezone(tz).date()
    except ValueError: return None


def add_months(d,months):
    idx=d.year*12+d.month-1+months;y,m=divmod(idx,12);m+=1
    return date(y,m,min(d.day,monthrange(y,m)[1]))


def derive_test_ratio(rows,tz):
    """Synthetic mock profile only; no inferred or cross-specimen pairing."""
    groups=defaultdict(list)
    for r in rows:
        if r.get("specimen_id") and r.get("code") in {"SYN:URINE_ALBUMIN","SYN:URINE_CREATININE"}:
            groups[r["specimen_id"]].append(r)
    results=[]
    for specimen,rs in groups.items():
        if len(rs)!=2 or {r["code"] for r in rs}!={"SYN:URINE_ALBUMIN","SYN:URINE_CREATININE"}: continue
        a,c=sorted(rs,key=lambda r:r["code"])
        if any(r.get("raw_unit")!="mg/dL" or r.get("specimen_type")!="urine" or r.get("comparator")!="eq" for r in rs): continue
        if a.get("effective_at")!=c.get("effective_at") or a.get("collection_kind") not in {"first_morning","random"} or a.get("collection_kind")!=c.get("collection_kind"): continue
        av,cv=number(a["result_value"]),number(c["result_value"])
        if av is None or cv is None or av<0 or cv<=0:continue
        day=local_day(a["effective_at"],tz)
        if day:
            results.append({"date":day.isoformat(),"kind":"mock_derived","event_ids":sorted(r["event_id"] for r in rs),
                            "specimen_id":specimen,"value":str(av*1000/cv),"unit":"mg/g"})
    return results


def evaluate_testing(snapshot:dict,screening:dict,policy:TestingPolicy, *, baseline_start:date|None=None, synthetic_test_mode:bool=False)->dict:
    """Assess recorded results, task status and limited draft screening clock.

    baseline_start is an optional explicit assessment-window start, not inferred
    from enrollment/diagnosis. No arbitrary baseline age cutoff is applied.
    """
    if screening["patient_id"]!=snapshot["patient_id"] or screening["as_of_at"]!=snapshot["as_of_at"] or screening["policy_profile"]!=policy.profile:
        raise ValueError("Screening/snapshot/policy mismatch")
    tz=ZoneInfo(snapshot["patient"]["care_timezone"]);today=timestamp(snapshot["as_of_at"]).astimezone(tz).date()
    if baseline_start is not None and (type(baseline_start) is not date or baseline_start>today):raise ValueError("Invalid baseline_start")
    tables=snapshot["tables"];review=snapshot.get("review_tables",{})
    labs=tables.get("lab_observations",[]);limited=review.get("lab_observations",[])
    states=snapshot["observation_states"]
    required=set(screening["indicated_tests"])
    if screening["documented_active_ckd"]:required.update(PAIR)
    ordinary=screening["pathway"] in {"adult_risk_screening","known_ckd_monitoring"} and not ({"ACUTE_CONTEXT_REVIEW","ENROLLMENT_REVIEW"} & set(screening["review_reasons"]))
    findings=[]
    def flag(rule,code,test,ids=()):
        findings.append({"rule_id":rule,"code":code,"test":test,"event_ids":sorted(set(ids))})
    results={}
    for test in PAIR:
        code=CODE[test]
        exact=[r for r in labs if r["code"]==code]
        bounded=[r for r in limited if r["code"]==code and states.get(r["event_id"])=="bounded"]
        coarse=[]
        if test=="eGFR" and policy.allow_coarse and synthetic_test_mode:
            coarse=[r for r in limited if r["code"]==code and states.get(r["event_id"])=="limited"
                    and r.get("status") in FINAL and r.get("gfr_indexing")=="indexed_1.73m2" and r.get("assay_method")=="lab_reported_standardized"
                    and not r.get("egfr_equation") and r.get("quality_flags")==["method_unknown"]]
        evidence=[]
        for kind,rs in (("exact",exact),("bounded",bounded),("coarse_test_only",coarse)):
            for r in rs:
                day=local_day(r["effective_at"],tz)
                if day and day<=today:
                    evidence.append({"date":day.isoformat(),"kind":kind,"event_ids":[r["event_id"]],"specimen_id":r.get("specimen_id"),
                                     "observation_id":r["observation_id"],"order_ref":r.get("order_ref")})
        mock=[]
        if test=="uACR" and synthetic_test_mode and policy.mock_derivation:
            mock=derive_test_ratio(labs,tz)
            measured_specimens={r.get("specimen_id") for r in labs+limited if r["code"]=="SYN:UACR"}
            mock=[r for r in mock if r["specimen_id"] not in measured_specimens]
            evidence.extend(mock)
            for ratio in mock:
                flag("DET-DQ-005","MOCK_DERIVED_ACR_TEST_ONLY",test,ratio["event_ids"])
        if test=="uACR" and synthetic_test_mode and policy.mock_derivation and not mock and not exact and not bounded:
            components=[r for r in labs+limited if r["code"] in {"SYN:URINE_ALBUMIN","SYN:URINE_CREATININE"}]
            if components:flag("DET-DQ-005","DERIVATION_NOT_SUPPORTED",test,[r["event_id"] for r in components])
        evidence.sort(key=lambda r:(r["date"],r["event_ids"]))
        newest=evidence[-1]["date"] if evidence else None
        latest=date.fromisoformat(newest) if newest else None
        eligible=[r for r in evidence if baseline_start is None or date.fromisoformat(r["date"])>=baseline_start]
        # Retain evidence even when a special pathway prevents routine interpretation.
        valid_window=bool(eligible)
        row_required=test in required
        gap=row_required and not valid_window and ordinary
        if gap:flag("DET-GAP-001" if test=="eGFR" else "DET-GAP-002","GFR_GAP" if test=="eGFR" else "UACR_GAP",test)
        rejected=[r for r in limited if r["code"]==code and r.get("status")=="rejected"]
        invalid=[r for r in limited if r["code"]==code and states.get(r["event_id"])=="invalid"]
        if rejected or invalid:flag("DET-ORD-003","INVALID_RESULT_REVIEW",test,[r["event_id"] for r in rejected+invalid])

        # Only simple screening policy clocks here; active signed plan or CKD
        # monitoring can override and is deliberately deferred to monitoring.
        plans=[r for r in tables.get("care_plans",[]) if r.get("test_type")==PLAN_CODE[test] and r.get("status")=="active"]
        due=None;due_source=None
        interval=screening["routine_interval_months"].get(test)
        if row_required and ordinary and latest and not screening["documented_active_ckd"] and not plans and interval and any(e["date"]==newest and e["kind"] in {"exact","bounded"} for e in evidence):
            due=add_months(latest,interval);due_source="draft_screening_interval"
        # A unique active signed plan with explicit date and no later accepted
        # result than its explicit anchor can identify an unsatisfied date.
        if row_required and ordinary and len(plans)==1:
            p=plans[0];anchor=local_day(p.get("anchor_at"),tz);pd=local_day(p.get("due_at"),tz)
            period=p.get("valid_period")
            start=local_day(period.get("start"),tz) if isinstance(period,dict) else None
            end=local_day(period.get("end"),tz) if isinstance(period,dict) else None
            valid_plan=p.get("approved_by")==AUTHORIZED and anchor and start and start<=today and (end is None or today<=end)
            if valid_plan and pd and pd>=anchor and (latest is None or latest<=anchor):
                due=pd;due_source="explicit_draft_plan";flag("DET-MON-004","PLAN_DATE_EVIDENCE",test,[p["event_id"]])
            elif valid_plan and pd is None and p.get("due_at") is None and p.get("frequency")==1 and latest and latest>=anchor and any(e["date"]==newest and e["kind"] in {"exact","bounded"} for e in evidence):
                due=add_months(latest,12);due_source="annual_draft_plan";flag("DET-MON-004","PLAN_DATE_EVIDENCE",test,[p["event_id"]])
        due_status="not_applicable" if not row_required or not ordinary else "due_unknown"
        if due:
            days=(due-today).days
            due_status="overdue" if days<0 else "due_today" if days==0 else "approaching_due" if policy.approach_days is not None and days<=policy.approach_days else "not_due"
        if due_status=="overdue":flag("DET-MON-005","OVERDUE_DRAFT",test)

        # Per-test history: claims are service evidence, not numerical results.
        # Attestation is bounded to its original explicit interval.
        coverage=[r for r in tables.get("coverage",[]) if r.get("domain")=="labs"]
        complete=[r for r in coverage if r.get("completeness")=="verified_complete_for_source" and
                  r.get("external_records_status") in {"not_applicable","verified_result"} and
                  (local_day(r.get("start_at"),tz) or date.max)<=(baseline_start or today) and
                  (local_day(r.get("end_at"),tz) or date.min)>=today]
        incomplete=any(r.get("completeness")!="verified_complete_for_source" or r.get("external_records_status") not in {"not_applicable","verified_result"} for r in coverage)
        attest=[]
        for r in coverage:
            start=local_day(r.get("attestation_window_start"),tz);end=local_day(r.get("attestation_window_end"),tz)
            if r.get("attestation_test_type")==PLAN_CODE[test] and r.get("attestation_status")=="not_tested" and r.get("attestation_source")=="SYN:VERIFIED_CLINICIAN" and start and end and start<=end<=today:
                contradicted=any(start<=date.fromisoformat(x["date"])<=end for x in evidence)
                if contradicted:flag("DET-GAP-003","ATTESTATION_CONFLICT",test,[r["event_id"]])
                else:attest.append({"start":start.isoformat(),"end":end.isoformat(),"event_id":r["event_id"]})
        claims=[]
        for r in tables.get("claims",[]):
            service=local_day(r.get("service_at"),tz)
            if r.get("service_code") in ({code,"SYN:GFR_TEST"} if test=="eGFR" else {code}) and r.get("adjudication_status")=="accepted" and service and service<=today:
                matched=any((r.get("result_ref") and r["result_ref"]==e.get("observation_id")) or (r.get("order_ref") and r["order_ref"]==e.get("order_ref")) for e in evidence)
                if not matched:claims.append(r)
        history="RESULT_RECORDED" if valid_window else "NO_RESULT_RECORDED" if complete and not incomplete else "HISTORY_UNKNOWN"
        if not valid_window and attest:history="CONFIRMED_NOT_TESTED_WINDOW_ONLY"
        if not valid_window and claims:
            history="COMPLETED_RESULT_UNAVAILABLE"
            if row_required:
                flag("DET-ORD-002","CLAIM_RESULT_UNAVAILABLE",test,[r["event_id"] for r in claims])
        if row_required and not valid_window:flag("DET-GAP-003",history,test,[r["event_id"] for r in claims] or [r["event_id"] for r in attest] or [r["event_id"] for r in coverage])

        orders=[]
        for r in tables.get("test_orders",[]):
            if r.get("test_code")!=code:continue
            eid=r["event_id"];oid=r["order_id"];status=r.get("status")
            if status in CANCELLED:
                order_state="cancelled"
                flag("DET-ORD-003","CANCELLED_ORDER",test,[eid])
            elif any(x.get("order_ref")==oid for x in evidence):order_state="fulfilled"
            elif any(x.get("order_ref")==oid for x in rejected):
                order_state="invalid"
            elif r.get("intent")!="order" or r.get("requester_id")!=AUTHORIZED:
                order_state="verify_authorization"
            elif status=="completed":order_state="completed_result_unavailable"
            elif status=="active":
                collected=local_day(r.get("collected_at"),tz)
                scheduled=local_day(r.get("scheduled_at"),tz)
                order_state="result_pending" if collected and collected<=today else "scheduled" if scheduled and scheduled>=today and r.get("appointment_status")=="booked" else "pending_order"
            else:order_state="verify_status"
            orders.append({"order_id":oid,"event_id":eid,"state":order_state,"scheduled_at":r.get("scheduled_at") if order_state=="scheduled" else None})
            if order_state in {"scheduled","pending_order","result_pending"}:flag("DET-ORD-002" if order_state=="result_pending" else "DET-ORD-001",order_state.upper(),test,[eid])
            elif order_state=="completed_result_unavailable":flag("DET-ORD-002","COMPLETED_RESULT_UNAVAILABLE",test,[eid])
        pending=any(r["state"] in {"scheduled","pending_order","result_pending"} for r in orders)
        unavailable=bool(claims) or any(r["state"]=="completed_result_unavailable" for r in orders)
        needs_reconciliation=unavailable or bool(invalid or rejected) or (row_required and not valid_window and history=="HISTORY_UNKNOWN") or any(f["code"]=="DERIVATION_NOT_SUPPORTED" and f["test"]==test for f in findings)
        results[test]={"indicated":row_required,"recorded_evidence":evidence,"latest_specimen_date":newest,
                       "window_start":baseline_start.isoformat() if baseline_start else None,
                       "result_available":valid_window,"gap":gap,"current_task_unmet":gap or due_status=="overdue","history_status":history,"coverage_event_ids":[r["event_id"] for r in coverage],
                       "not_tested_attestations":attest,"claim_event_ids":[r["event_id"] for r in claims],
                       "orders":orders,"pending_followup":pending,"result_reconciliation_needed":needs_reconciliation,
                       "avoid_duplicate_order":pending or unavailable,"draft_due_date":due.isoformat() if due else None,
                       "draft_due_source":due_source,"draft_due_status":due_status}
    gaps=[t for t in PAIR if results[t]["gap"]]
    if set(PAIR)<=required and ordinary:
        if len(gaps)==2:flag("DET-SCR-005","BASELINE_GAP",None)
        elif len(gaps)==1:flag("DET-GAP-004","INCOMPLETE_PAIR",None)
    pair_status=("baseline_gap" if len(gaps)==2 else "incomplete_pair" if len(gaps)==1 else "both_results_recorded") if set(PAIR)<=required and ordinary else "not_assessed"
    # Recorded pair is not proof that a current task/window is completed.
    return {"patient_id":snapshot["patient_id"],"as_of_at":snapshot["as_of_at"],"policy_profile":policy.profile,
            "clinical_approval":False,"routine_assessment_scope":ordinary,"tests":results,"pair_status":pair_status,
            "findings":findings}
