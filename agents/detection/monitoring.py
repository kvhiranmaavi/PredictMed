"""Draft CKD category and monitoring assessment from Stage A evidence.
No diagnosis, risk probability, autonomous clinical action or priority routing.
"""
from __future__ import annotations
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

from .data_loader import ROOT,read_json
from .data_validator import number
from .snapshot_builder import timestamp
from .screening import PAIR
from .testing_assessment import add_months,local_day,PLAN_CODE,AUTHORIZED

POLICY_PATH=ROOT/"config"/"Policy_Profiles.json"
G_NAMES=("G5","G4","G3b","G3a","G2","G1")
A_NAMES=("A1","A2","A3")


@dataclass(frozen=True)
class MonitoringPolicy:
    profile: str
    version: str
    grid: tuple
    g_order: tuple
    a_order: tuple
    acr_cutoffs: tuple
    annual_minimum: bool
    approach_days: int|None
    post_aki_months: int|None
    surveillance_years: int|None


def load_monitoring_policy(profile=None,path:str|Path=POLICY_PATH):
    doc=read_json(path);name=profile or doc["default_profile"]
    def resolve(key,chain=()):
        if key in chain or key not in doc["policies"]:raise ValueError("Invalid monitoring profile inheritance")
        p=doc["policies"][key];b=p.get("base")
        return {**(resolve(b,chain+(key,)) if b else {}),**p}
    p=resolve(name)
    if p.get("clinical_approval") is not False or p.get("frequency_grid_is_automatic_due_date") is not False:
        raise ValueError("Only draft, nonautomatic grid policy is supported")
    grid=tuple(tuple(r) for r in p["frequency_grid"]);g=tuple(p["frequency_grid_stage_order"]);a=tuple(p["frequency_grid_acr_order"])
    if len(grid)!=len(g) or set(g)!=set(G_NAMES) or len(g)!=6 or a!=A_NAMES or any(len(r)!=3 or any(x not in (1,2,3,4,"4+") for x in r) for r in grid):
        raise ValueError("Invalid monitoring matrix")
    cut=p.get("native_acr_cutoffs",{"mg/g":[30,300],"mg/mmol":[3,30]})
    ac=tuple((unit,tuple(Decimal(str(x)) for x in cut[unit])) for unit in ("mg/g","mg/mmol"))
    if any(len(x)!=2 or not 0<x[0]<x[1] for _,x in ac):raise ValueError("Invalid ACR cutoffs")
    for key in ("approaching_days","follow_up_calendar_months","surveillance_years_minimum"):
        v=p.get(key)
        if v is not None and (type(v) is not int or v<0 or (key!="approaching_days" and v==0)):raise ValueError("Invalid monitoring timing")
    return MonitoringPolicy(name,doc["version"],grid,g,a,ac,p.get("ckd_annual_minimum") is True,p.get("approaching_days"),p.get("follow_up_calendar_months"),p.get("surveillance_years_minimum"))


def classify_interval(value,comparator,low,high,breaks,names):
    """Only return a category if every possible nonnegative value lies in it."""
    v=number(value);lo=Decimal(0);hi=Decimal("Infinity");inclusive_lo=True;inclusive_hi=False
    if comparator in {"eq","="} and v is not None:lo=hi=v;inclusive_hi=True
    elif comparator in {"lt","<","le","<="} and v is not None:hi=v;inclusive_hi=comparator in {"le","<="}
    elif comparator in {"gt",">","ge",">="} and v is not None:lo=v;inclusive_lo=comparator in {"ge",">="}
    elif comparator=="interval":
        lo,hi=number(low),number(high);inclusive_hi=True
        if lo is None or hi is None:return None
    else:return None
    if lo<0 or hi<lo or (lo==hi and not (inclusive_lo and inclusive_hi)):return None
    possible=[]
    for left,right,name in zip((Decimal(0),*breaks),(*breaks,Decimal("Infinity")),names):
        # category bins include left and exclude right.
        if hi<left or (hi==left and not inclusive_hi) or lo>=right:continue
        possible.append(name)
    return possible[0] if len(possible)==1 else None


def classify_g(row):
    if row.get("raw_unit") not in {"mL/min/1.73m2","mL/min/1.73 m2"} or row.get("gfr_indexing")!="indexed_1.73m2":return None
    return classify_interval(row.get("result_value"),row.get("comparator"),row.get("bound_low"),row.get("bound_high"),tuple(map(Decimal,(15,30,45,60,90))),G_NAMES)


def classify_a(row,policy):
    cut=dict(policy.acr_cutoffs).get(row.get("raw_unit"))
    if not cut:return None
    return classify_interval(row.get("result_value"),row.get("comparator"),row.get("bound_low"),row.get("bound_high"),cut,A_NAMES)


def evaluate_monitoring(snapshot,screening,testing,policy):
    for x in (screening,testing):
        if x["patient_id"]!=snapshot["patient_id"] or x["as_of_at"]!=snapshot["as_of_at"] or x["policy_profile"]!=policy.profile:
            raise ValueError("Mismatched monitoring input")
    tables=snapshot["tables"];review=snapshot["review_tables"]
    tz=ZoneInfo(snapshot["patient"]["care_timezone"]);today=timestamp(snapshot["as_of_at"]).astimezone(tz).date()
    findings=[]
    def flag(rule,code,ids=(),test=None):
        findings.append({"rule_id":rule,"code":code,"event_ids":sorted(set(ids)),"test":test})

    events=snapshot["selected_events"]
    contexts=tables["clinical_contexts"]
    context_dates=[(local_day(events[r["event_id"]]["effective_at"],tz),r) for r in contexts]
    context_dates=[(d,r) for d,r in context_dates if d is not None]
    current=[r for d,r in context_dates if d==max(x[0] for x in context_dates)] if context_dates else []
    stable=bool(current) and all(r.get("gfr_stability")=="stable" and r.get("akd_aki_status") not in {"active_suspected","documented","unknown"} for r in current)
    scope=testing["routine_assessment_scope"] and stable and screening["adult_status"]=="adult"
    labs={r["event_id"]:r for r in tables["lab_observations"]+review["lab_observations"]}
    contexts_by_id={r["event_id"]:r for r in contexts}
    def confounded(row):
        return any(contexts_by_id.get(ref,{}).get("factor_status") is True for ref in (row.get("context_refs") or []))
    categories={}
    for test,rule in (("eGFR","DET-CKD-001"),("uACR","DET-CKD-002")):
        evid=testing["tests"][test]["recorded_evidence"]
        last=max((r["date"] for r in evid),default=None)
        newest=[r for r in evid if r["date"]==last]
        cats=[];ids=[];quality=[]
        for item in newest:
            ids+=item["event_ids"]
            if item["kind"]=="mock_derived":
                # Test-only calculated value, never promoted to exact input.
                if test=="uACR":cats.append(classify_a({"result_value":item["value"],"comparator":"eq","raw_unit":item["unit"]},policy));quality.append("mock_derived")
                continue
            row=labs.get(item["event_ids"][0])
            if not row:cats.append(None);continue
            if confounded(row):
                flag("DET-REV-008","CONFOUNDED_CATEGORY_REVIEW",[row["event_id"]],test);cats.append(None);continue
            cat=classify_g(row) if test=="eGFR" else classify_a(row,policy)
            if test=="uACR" and row.get("comparator")=="eq" and number(row["result_value"])==dict(policy.acr_cutoffs).get(row.get("raw_unit"),(None,None))[1]:
                flag(rule,"UPPER_ACR_BOUNDARY_DRAFT",[row["event_id"]],test)
            cats.append(cat);quality.append(item["kind"])
        # Conservative: no stable categories in unsupported current contexts.
        category=cats[0] if scope and cats and cats[0] is not None and all(x==cats[0] for x in cats) else None
        unknown="G_UNKNOWN" if test=="eGFR" else "A_UNKNOWN"
        categories[test]={"category":category or unknown,"specimen_date":last,"event_ids":sorted(set(ids)),"evidence_kinds":sorted(set(quality))}
        if ids:flag(rule,category or unknown,ids,test)
    g=categories["eGFR"]["category"];a=categories["uACR"]["category"]
    known=screening["documented_active_ckd"];suggestion=None
    if known and scope:
        flag("DET-MON-001","CKD_ANNUAL_MINIMUM")
        if g in policy.g_order and a in policy.a_order and not any(k in {"mock_derived","coarse_test_only"} for t in categories.values() for k in t["evidence_kinds"]):
            suggestion=policy.grid[policy.g_order.index(g)][policy.a_order.index(a)]
            flag("DET-MON-002","MATRIX_SUGGESTION",categories["eGFR"]["event_ids"]+categories["uACR"]["event_ids"])
        else:flag("DET-MON-002","CATEGORY_INCOMPLETE_PLAN_REVIEW")
        if g in {"G4","G5"}:flag("DET-MON-002","ADVANCED_STAGE_PLAN_REVIEW")

    def date_status(d):
        if d is None:return "due_unknown"
        days=(d-today).days
        return "overdue" if days<0 else "due_today" if days==0 else "approaching_due" if policy.approach_days is not None and days<=policy.approach_days else "not_due"
    def valid_plan(p):
        vp=p.get("valid_period") or {}
        if not isinstance(vp,dict):return False
        start=local_day(vp.get("start"),tz);end=local_day(vp.get("end"),tz)
        return p.get("status")=="active" and p.get("approved_by")==AUTHORIZED and start is not None and start<=today and (end is None if vp.get("end") is None else end is not None and today<=end)
    def latest_normal(test):
        # Mock/coarse result is not a clinical schedule anchor.
        ed=[date.fromisoformat(r["date"]) for r in testing["tests"][test]["recorded_evidence"] if r["kind"] in {"exact","bounded"} and not any(confounded(labs.get(eid,{})) for eid in r["event_ids"])]
        return max(ed,default=None)
    tasks={}
    for test in PAIR:
        t=testing["tests"][test];latest=latest_normal(test);due=None;source=None;plan_ids=[]
        indicated=t["indicated"];interval=screening["routine_interval_months"].get(test)
        plans=[p for p in tables["care_plans"] if p.get("test_type")==PLAN_CODE[test] and p.get("status")=="active"]
        valid=[p for p in plans if valid_plan(p)]
        if scope and indicated:
            if plans:
                plan_ids=[p["event_id"] for p in plans]
                if len(valid)==1 and len(plans)==1:
                    p=valid[0];anchor=local_day(p.get("anchor_at"),tz);explicit=local_day(p.get("due_at"),tz);frequency=p.get("frequency")
                    if explicit and (anchor is None or explicit>=anchor) and (latest is None or anchor is not None and latest<=anchor):
                        due=explicit;source="clinician_plan_date"
                    elif p.get("due_at") is None and type(frequency) is int and frequency in (1,2,3,4):
                        basis=latest if latest is not None and (anchor is None or latest>=anchor) else anchor
                        if basis and basis<=today:due=add_months(basis,12//frequency);source="clinician_plan_frequency"
                    if not due:flag("DET-MON-003","PLAN_RECONCILIATION",plan_ids,test)
                    else:flag("DET-MON-003","PLAN_ACTIVE",plan_ids,test)
                else:flag("DET-MON-003","PLAN_CONFLICT_OR_UNVERIFIED",plan_ids,test)
            elif known and policy.annual_minimum and latest:
                due=add_months(latest,12);source="ckd_annual_minimum_draft"
            elif interval and latest:
                due=add_months(latest,interval);source="screening_interval_draft"
            else:flag("DET-MON-003","PLAN_UNSPECIFIED",(),test)
        status=date_status(due) if indicated and scope else "not_applicable"
        if due:flag("DET-MON-004","DUE_DATE_CALCULATED",plan_ids,test)
        if status in {"overdue","due_today","approaching_due"}:
            flag("DET-MON-005",status.upper(),plan_ids,test)
        tasks[test]={"indicated":indicated,"latest_specimen_date":latest.isoformat() if latest else None,
                     "due_date":due.isoformat() if due else None,"due_status":status,"due_source":source,"plan_event_ids":plan_ids,
                     "pending_followup":t["pending_followup"],"avoid_duplicate_order":t["avoid_duplicate_order"],
                     "recorded_gap":t["gap"],"current_task_unmet":t["gap"] or status=="overdue"}
    separate=[]
    for kind in ("AKI_followup","confirmatory_GFR","confirmatory_UACR"):
        candidates=[p for p in tables["care_plans"] if p.get("test_type")==kind and p.get("status")=="active"]
        if not candidates:continue
        ids=[p["event_id"] for p in candidates];valid=[p for p in candidates if valid_plan(p)];d=None;state="due_unknown"
        if len(valid)==len(candidates)==1:
            p=valid[0];anchor=local_day(p.get("anchor_at"),tz);d=local_day(p.get("due_at"),tz)
            if not d and kind=="AKI_followup" and anchor and policy.post_aki_months and any(local_day(r.get("aki_recovery_discharge_at"),tz)==anchor for r in contexts):
                d=add_months(anchor,policy.post_aki_months)
            # Existing new result needs task-specific verification, no automatic
            # claim of recovery/chronicity. Do not label as still unsatisfied.
            relevant=PAIR if kind=="AKI_followup" else ("eGFR",) if kind=="confirmatory_GFR" else ("uACR",)
            newer=anchor and any(latest_normal(t) and latest_normal(t)>anchor for t in relevant)
            if d and anchor and d<anchor:d=None
            if newer:state="completion_review"
            elif not scope:state="context_review"
            elif d:state=date_status(d)
        rule="DET-MON-006" if kind=="AKI_followup" else "DET-MON-004"
        flag(rule,"POST_AKI_REVIEW" if kind=="AKI_followup" else "CONFIRMATION_PLAN_REVIEW",ids,kind)
        if state in {"overdue","due_today","approaching_due"}:
            flag("DET-MON-005",state.upper(),ids,kind)
        separate.append({"task":kind,"due_date":d.isoformat() if d else None,"due_status":state,"plan_event_ids":ids,
                         "minimum_surveillance_years":policy.surveillance_years if kind=="AKI_followup" else None})
    if any(r.get("akd_aki_status")=="recovered" for r in contexts) and not any(t["task"]=="AKI_followup" for t in separate):
        flag("DET-MON-006","POST_AKI_PLAN_REVIEW",[r["event_id"] for r in contexts if r.get("akd_aki_status")=="recovered"])
    return {"patient_id":snapshot["patient_id"],"as_of_at":snapshot["as_of_at"],"policy_profile":policy.profile,"clinical_approval":False,
            "stable_routine_scope":scope,"documented_ckd":known,"G":g,"A":a,"categories":categories,
            "matrix_suggested_assessments_per_year":suggestion,"matrix_is_automatic_due_date":False,
            "annual_minimum_draft":known and scope and policy.annual_minimum,"routine_tasks":tasks,"separate_tasks":separate,"findings":findings}
