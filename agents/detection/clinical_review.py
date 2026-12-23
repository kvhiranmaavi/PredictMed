"""Draft, evidence-based clinical review flags for the synthetic Stage A contract.

No autonomous diagnosis, medication action, referral, emergency notification or
ML prediction. Thresholds implement the supplied research specification only.
"""
from __future__ import annotations
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

from .data_loader import ROOT,read_json
from .data_validator import number
from .snapshot_builder import timestamp,DatasetError
from .testing_assessment import local_day,add_months
from .monitoring import classify_g

POLICY_PATH=ROOT/"config"/"Policy_Profiles.json"
D=Decimal


@dataclass(frozen=True)
class ClinicalPolicy:
    profile:str
    version:str
    chronicity_months:int|None
    chronicity_days:int|None
    nice_progression:bool
    acr_cutoffs:tuple


def load_clinical_policy(profile=None,path:str|Path=POLICY_PATH):
    doc=read_json(path);name=profile or doc["default_profile"]
    def resolve(key,chain=()):
        if key in chain or key not in doc["policies"]:raise ValueError("Invalid clinical policy")
        p=doc["policies"][key];b=p.get("base")
        return {**(resolve(b,chain+(key,)) if b else {}),**p}
    p=resolve(name)
    if p.get("clinical_approval") is not False:raise ValueError("Draft clinical policy only")
    months,days=p.get("chronicity_calendar_months"),p.get("chronicity_days")
    if (months is None)==(days is None) or any(type(x) is not int or x<=0 for x in (months,days) if x is not None):raise ValueError("Unresolved chronicity policy")
    cuts=p.get("native_acr_cutoffs",{"mg/g":[30,300],"mg/mmol":[3,30]})
    return ClinicalPolicy(name,doc["version"],months,days,p.get("sustained_decline_percent_inclusive")==25,tuple((k,D(str(v[0]))) for k,v in cuts.items()))


def evaluate_clinical_review(snapshot,screening,testing,monitoring,policy):
    for r in (screening,testing,monitoring):
        if r["patient_id"]!=snapshot["patient_id"] or r["as_of_at"]!=snapshot["as_of_at"] or r["policy_profile"]!=policy.profile:raise ValueError("Clinical input mismatch")
    tz=ZoneInfo(snapshot["patient"]["care_timezone"]);cutoff=timestamp(snapshot["as_of_at"]);today=cutoff.astimezone(tz).date()
    tables=snapshot["tables"];review=snapshot["review_tables"];findings=[]
    def flag(rule,code,ids=(),detail=None):
        f={"rule_id":rule,"code":code,"event_ids":sorted(set(ids))}
        if detail is not None:f["detail"]=detail
        if f not in findings:findings.append(f)

    ctx=tables["clinical_contexts"];ctx_by_id={r["event_id"]:r for r in ctx};events=snapshot["selected_events"]
    dates=[(local_day(events[r["event_id"]]["effective_at"],tz),r) for r in ctx]
    dates=[(d,r) for d,r in dates if d is not None]
    latest_ctx=[r for d,r in dates if d==max(x[0] for x in dates)] if dates else []
    def context_ok(r):
        linked=[ctx_by_id.get(ref) for ref in (r.get("context_refs") or [])]
        if linked:return all(c is not None and c.get("factor_status") is False and c.get("gfr_stability")=="stable" for c in linked)
        return bool(latest_ctx) and all(c.get("factor_status") is False and c.get("gfr_stability")=="stable" for c in latest_ctx)
    def ids(rows):return [r["event_id"] for r in rows]
    def day(r):return local_day(r["effective_at"],tz)
    def instant(r,key="effective_at"):
        try:return timestamp(r.get(key))
        except DatasetError:return None
    accepted=tables["lab_observations"]
    # Deduplicate by actual specimen and analyte, not by date alone.
    def series(code,clean=True):
        seen=set();out=[]
        for r in sorted(accepted,key=lambda r:(day(r) or today,r["event_id"])):
            if r["code"]!=code or r.get("comparator") not in {"eq","="} or number(r.get("result_value")) is None or not day(r) or not r.get("specimen_id"):continue
            if clean and not context_ok(r):continue
            key=r["specimen_id"]
            if key in seen:continue
            seen.add(key);out.append(r)
        return out
    def value(r):return number(r["result_value"])
    def acr_abnormal(r):return value(r)>=dict(policy.acr_cutoffs)[r["raw_unit"]]
    def compatible_g(x,y):
        return x.get("egfr_equation")==y.get("egfr_equation")=="CKD_EPI_2021_cr" and x.get("gfr_indexing")==y.get("gfr_indexing")=="indexed_1.73m2"
    def compatible_a(x,y):
        return x.get("collection_kind")==y.get("collection_kind") in {"first_morning","random"}
    def gap_ok(x,y,domain):
        old,new=day(x),day(y)
        if domain=="a" or policy.chronicity_days is None:return new>=add_months(old,policy.chronicity_months or 3)
        return (new-old).days>=policy.chronicity_days
    def acr_mg(r):return value(r)*(D("8.84") if r["raw_unit"]=="mg/mmol" else D(1))

    known=screening["documented_active_ckd"]
    refuted=[r for r in tables["conditions"] if r["code"]=="SYN:CKD" and r["verification_status"]=="refuted"]
    confirmed=[r for r in tables["conditions"] if r["code"]=="SYN:CKD" and r["verification_status"]=="confirmed" and r["clinical_status"]=="active"]
    contradictory=bool(refuted and confirmed)
    if contradictory:
        known=False;flag("DET-CKD-005","DIAGNOSIS_CONTRADICTION",ids(refuted+confirmed))
    if known:flag("DET-CKD-005","DOCUMENTED_CONFIRMED_CKD",ids(confirmed))
    if any(r["service_code"]=="SYN:CLAIM_CKD" for r in tables["claims"]) and not known:
        flag("DET-CKD-005","CLAIM_DIAGNOSIS_UNVERIFIED",ids([r for r in tables["claims"] if r["service_code"]=="SYN:CLAIM_CKD"]))

    stable=monitoring["stable_routine_scope"]
    g_all=series("SYN:EGFR",False);a_all=series("SYN:UACR",False)
    g=series("SYN:EGFR");a=series("SYN:UACR")
    g=[r for r in g if r.get("egfr_equation")=="CKD_EPI_2021_cr" and r.get("gfr_indexing")=="indexed_1.73m2"]
    # Positive evidence remains visible even if context needs review.
    low=monitoring["G"] in {"G3a","G3b","G4","G5"}
    high=monitoring["A"] in {"A2","A3"}
    adult=screening["adult_status"]=="adult"
    ordinary_context=screening["pathway"] in {"adult_risk_screening","known_ckd_monitoring"}
    if adult and ordinary_context and g_all and value(g_all[-1])<60 and g_all[-1].get("egfr_equation")=="CKD_EPI_2021_cr":low=True
    if adult and ordinary_context and a_all and acr_abnormal(a_all[-1]):high=True
    positive_ids=(monitoring["categories"]["eGFR"]["event_ids"] if low else [])+(monitoring["categories"]["uACR"]["event_ids"] if high else [])
    markers=[r for r in tables["assessment_markers"] if r.get("marker_kind") in {"imaging","hematuria","pathology","transplant"} and r.get("chronicity_supported") is True]
    if low and g_all:positive_ids+=ids(g_all[-1:])
    if high and a_all:positive_ids+=ids(a_all[-1:])
    positive=low or high or bool(markers)
    abnormal_refs=[r for r in g_all+a_all if (r["code"]=="SYN:EGFR" and value(r)<60) or (r["code"]=="SYN:UACR" and acr_abnormal(r))]
    for r in abnormal_refs:
        if not context_ok(r):
            flag("DET-REV-008","CONTEXT_UNCERTAIN_OR_CONFOUNDED",[r["event_id"]])
    for f in snapshot["findings"]:
        if f["code"]=="CONFLICTING_SPECIMEN_RESULTS":flag("DET-REV-008","DISCORDANT_RESULTS",f["event_ids"])
    # Preserve independently verified imaging/history without making a diagnosis.
    chronic_rows=[]
    if stable:
        tail=[]
        for r in g:
            if value(r)>=60:tail=[]
            else:tail.append(r)
        if len(tail)>=2 and gap_ok(tail[0],tail[-1],"g") and compatible_g(tail[0],tail[-1]):chronic_rows.extend([tail[0],tail[-1]])
        tail=[]
        for r in a:
            if not acr_abnormal(r):tail=[]
            else:tail.append(r)
        if len(tail)>=2 and gap_ok(tail[0],tail[-1],"a") and compatible_a(tail[0],tail[-1]):chronic_rows.extend([tail[0],tail[-1]])
    diabetes=any(r["code"] in {"SYN:T1D","SYN:T2D"} and r["verification_status"]=="confirmed" and r["clinical_status"]=="active" for r in tables["conditions"])
    if stable and diabetes and any(acr_abnormal(r) for r in a_all):
        # Proposed fixture collection episode: latest three distinct specimens
        # over 3–6 calendar months. Separate abnormal-date chronicity check.
        trio=a[-3:];ab=[r for r in trio if acr_abnormal(r)]
        if len(trio)==3 and len(ab)>=2 and add_months(day(trio[0]),3)<=day(trio[-1])<=add_months(day(trio[0]),6) and all(compatible_a(trio[0],r) for r in trio):
            flag("DET-CNF-003","ALBUMINURIA_PERSISTENCE_SUPPORTED",ids(trio))
            if gap_ok(ab[0],ab[-1],"a"):chronic_rows.extend([ab[0],ab[-1]])
        else:flag("DET-CNF-003","CONFIRMATION_INCOMPLETE",ids(trio))
    chronicity="supported" if markers or chronic_rows else "not_established" if positive else "unknown"
    if chronicity=="supported":flag("DET-CKD-004","CHRONICITY_EVIDENCE_SUPPORTED",ids(markers+chronic_rows))
    if not known and positive:
        status="POSSIBLE_CKD"
        flag("DET-CKD-003",status,positive_ids+ids(markers))
        if chronicity!="supported":
            flag("DET-CKD-004","CHRONICITY_NOT_ESTABLISHED",positive_ids)
            flag("DET-CNF-004","CHRONICITY_REASSESSMENT_REVIEW",positive_ids)
        if low:flag("DET-CNF-001","CONFIRM_GFR_REVIEW",monitoring["categories"]["eGFR"]["event_ids"])
    elif known:status="DOCUMENTED_CONFIRMED_CKD"
    else:
        reviewed=any(r.get("details_code")=="SYN:REVIEWED_OTHER_CKD_RISKS" and r.get("status") is False and r.get("verified_by")=="SYN:VERIFIED_CLINICIAN" for r in tables["risk_facts"])
        complete=all(any(r["domain"]==domain and r.get("completeness")=="verified_complete_for_source" and r.get("external_records_status") in {"not_applicable","verified_result"} for r in tables["coverage"]) for domain in ("labs","diagnoses"))
        normal_g=monitoring["G"] in {"G1","G2"}
        # A bounded >=60 result proves no low GFR even if G1/G2 ambiguous.
        if stable:
            for e in testing["tests"]["eGFR"]["recorded_evidence"]:
                if e["date"]!=testing["tests"]["eGFR"]["latest_specimen_date"] or e["kind"]!="bounded":continue
                for row in review["lab_observations"]:
                    if row["event_id"] in e["event_ids"] and row.get("comparator") in {"ge","gt",">=",">"} and number(row["result_value"])>=60:normal_g=True
        status="NO_EVIDENCE_IN_AVAILABLE_RECORDS" if stable and normal_g and monitoring["A"]=="A1" and reviewed and complete and not contradictory and not any(f["code"] in {"DISCORDANT_RESULTS","CONFIRMATION_INCOMPLETE","CONTEXT_UNCERTAIN_OR_CONFOUNDED"} for f in findings) else "UNKNOWN_CKD_STATUS"
        flag("DET-CKD-006",status,monitoring["categories"]["eGFR"]["event_ids"]+monitoring["categories"]["uACR"]["event_ids"])
    if high:
        if known and monitoring["A"]=="A3":flag("DET-REV-006","MARKED_ALBUMINURIA_REVIEW",monitoring["categories"]["uACR"]["event_ids"])
        last=a_all[-1:] 
        if not known or any(r.get("collection_kind")!="first_morning" for r in last):
            flag("DET-CNF-002","CONFIRM_ACR_REVIEW",monitoring["categories"]["uACR"]["event_ids"])
    if any(r["code"]=="SYN:URINE_OCCULT_BLOOD" and r.get("result_value") in {"1+","2+","3+","4+"} for r in accepted):
        flag("DET-REV-008","HEMATURIA_REVIEW",ids([r for r in accepted if r["code"]=="SYN:URINE_OCCULT_BLOOD"]))

    # Draft comparator selection: latest and earliest compatible sample within
    # previous 12 calendar months; date-distinct, exact, nonconfounded only.
    def pair(rows,compatible):
        if len(rows)<2:return None
        last=rows[-1];eligible=[r for r in rows[:-1] if add_months(day(last),-12)<=day(r)<day(last) and compatible(r,last)]
        return (eligible[0],last) if eligible else None
    if known and stable:
        gp=pair(g,compatible_g);ap=pair(a,compatible_a)
        if gp and value(gp[0])>0:
            old,new=gp;decline=(value(old)-value(new))/value(old)
            if abs(decline)>D(".20"):flag("DET-REV-001","EGFR_CHANGE_REVIEW",ids(gp),{"direction":"decline" if decline>0 else "improvement","percent":str(abs(decline)*100)})
            if decline>D(".30"):
                for med in tables["medications"]:
                    if med.get("drug_code")!="SYN:RAASI" or med.get("status")!="reported_taking":continue
                    start=local_day(med.get("start_at"),tz)
                    if start and day(old)<start<=day(new):flag("DET-REV-002","POST_THERAPY_DECLINE_REVIEW",ids([old,new,med]),{"attribution":"not_established"})
                    elif start is None:flag("DET-REV-002","MEDICATION_TIMING_UNKNOWN",ids([med]))
            if policy.nice_progression:
                span=[r for r in g if day(old)<=day(r)<=day(new) and compatible_g(old,r)]
                distinct=len({day(r) for r in span})>=3
                marker=any(r.get("finding")=="Clinician reviewed sustained decline over three comparable eGFR measurements" for r in tables["assessment_markers"])
                sustained=distinct and (day(new)-day(old)).days>=90 and all(value(x)>=value(y) for x,y in zip(span,span[1:]))
                # Absolute/year criterion not extrapolated from less than full year.
                absolute=value(old)-value(new)>=15 and day(new)>=add_months(day(old),12)
                if sustained and marker and ((decline>=D(".25") and classify_g(old)!=classify_g(new)) or absolute):
                    flag("DET-REV-007","NICE_ACCELERATED_REVIEW",ids(span))
        if ap and acr_mg(ap[0])>0 and acr_mg(ap[1])>=2*acr_mg(ap[0]):
            flag("DET-REV-003","ACR_DOUBLING_REVIEW",ids(ap))

    # Acute pattern: exact timestamps, actual values; never fabricate a baseline.
    # Date-only events use conservative day bounds; a 2-day date gap cannot
    # establish 48 hours, but a <7-day gap can establish the 7-day criterion.
    acute_ids=[];acute_reasons=[];uncertain=False
    scr=series("SYN:SCR",False)
    def scr_mg(r):return value(r) if r["raw_unit"]=="mg/dL" else value(r)/D("88.4")
    if len(scr)>=2:
        new=max(scr,key=lambda r:(day(r),instant(r) or cutoff,r["event_id"]))
        for old in scr:
            if old is new:continue
            x,y=instant(old),instant(new);delta=day(new)-day(old)
            if x and y:
                elapsed=y-x
                if elapsed<=timedelta(0):continue
                h48=elapsed<=timedelta(hours=48);d7=elapsed<=timedelta(days=7)
                maybe48=h48;maybe7=d7
            else:
                if delta.days<0:continue
                h48=delta.days==1;d7=1<=delta.days<=6
                maybe48=delta.days<=2;maybe7=delta.days<=7
            ov,nv=scr_mg(old),scr_mg(new)
            rise=(value(new)-value(old)>=D("26.5")) if old["raw_unit"]==new["raw_unit"] and new["raw_unit"]!="mg/dL" else nv-ov>=D(".3")
            ratio=ov>0 and nv>=D("1.5")*ov
            if rise and h48 or ratio and d7:
                acute_ids+=ids([old,new]);acute_reasons.append("SCR_ABSOLUTE" if rise and h48 else "SCR_RELATIVE")
            elif (rise and maybe48 or ratio and maybe7) and not (x and y):
                uncertain=True;flag("DET-REV-004","ACUTE_TIMING_UNRESOLVED",ids([old,new]))
    for r in series("SYN:UO_RATE",False):
        x,y=instant(r),instant(r,"effective_end_at")
        weights=[number(ctx_by_id.get(k,{}).get("weight_kg")) for k in (r.get("context_refs") or [])]
        if value(r)<D(".5") and x and y and y<=cutoff and y-x>=timedelta(hours=6) and any(v is not None and v>0 for v in weights):
            acute_ids.append(r["event_id"]);acute_reasons.append("URINE_OUTPUT")
    for c in latest_ctx:
        if c.get("akd_aki_status") in {"active_suspected","documented"}:
            acute_ids.append(c["event_id"]);acute_reasons.append("CLINICIAN_ACUTE_CONTEXT")
    active_aki=[r for r in tables["conditions"] if r["code"]=="SYN:AKI" and r["verification_status"]=="confirmed" and r["clinical_status"]=="active"]
    acute_ids+=ids(active_aki)
    if active_aki:acute_reasons.append("DOCUMENTED_AKI")
    possible_aki=bool(acute_ids)
    if possible_aki:flag("DET-REV-004","POSSIBLE_AKI_REVIEW",acute_ids,{"criteria":sorted(set(acute_reasons))})
    urgent=[]
    # Preserve a visible preliminary critical flag even though it cannot
    # complete a test. Never consume future-effective/quarantined events.
    for r in accepted+review["lab_observations"]:
        eid=r["event_id"]
        if r.get("critical_flag") is True and r.get("status") in {"final","corrected","amended","preliminary"} and eid in events and events[eid]["validation_state"]=="accepted" and snapshot["observation_states"].get(eid)!="invalid":
            urgent.append(eid)
    urgent+=ids([r for r in latest_ctx if r.get("urgent_flag") is True])
    if urgent:flag("DET-REV-005","URGENT_ASSESSMENT_REVIEW",urgent)

    referral=[]
    if known and stable:
        if monitoring["G"] in {"G4","G5"}:referral.append("ADVANCED_GFR");flag("DET-REV-006","REFERRAL_ADVANCED_GFR",monitoring["categories"]["eGFR"]["event_ids"])
        def severe(r):return value(r)>(D(70) if r["raw_unit"]=="mg/mmol" else D(700))
        if len(a)>=2 and all(severe(r) for r in a[-2:]) and gap_ok(a[-2],a[-1],"a") and compatible_a(a[-2],a[-1]):
            referral.append("PERSISTENT_HIGH_ACR");flag("DET-REV-006","REFERRAL_PERSISTENT_HIGH_ACR",ids(a[-2:]))
        hem=[r for r in markers if r["marker_kind"]=="hematuria"]
        if monitoring["A"]=="A3" and hem:
            referral.append("ALBUMINURIA_HEMATURIA");flag("DET-REV-006","REFERRAL_ALBUMINURIA_HEMATURIA",ids(hem)+monitoring["categories"]["uACR"]["event_ids"])
        uncertain_cause=[r for r in confirmed if r.get("ckd_cause")=="uncertain"]
        if uncertain_cause:referral.append("VERIFIED_CAUSE_UNCERTAIN");flag("DET-REV-006","REFERRAL_CAUSE_REVIEW",ids(uncertain_cause))
        if policy.nice_progression and any(f["code"]=="NICE_ACCELERATED_REVIEW" for f in findings):referral.append("NICE_ACCELERATED_REVIEW")
    # No unapproved KFRE cutoff. External report is not model probability.
    external=[r for r in tables["clinical_observations"] if r["code"]=="SYN:EXTERNAL_KFRE_5Y"]
    if external:flag("DET-REV-006","EXTERNAL_RISK_THRESHOLD_UNRESOLVED",ids(external))
    review_codes={f["code"] for f in findings}
    clinical=bool(possible_aki or urgent or referral or uncertain or review_codes & {"POSSIBLE_CKD","CONFIRM_ACR_REVIEW","EGFR_CHANGE_REVIEW","ACR_DOUBLING_REVIEW","POST_THERAPY_DECLINE_REVIEW","NICE_ACCELERATED_REVIEW","CONTEXT_UNCERTAIN_OR_CONFOUNDED","DISCORDANT_RESULTS","CLAIM_DIAGNOSIS_UNVERIFIED","DIAGNOSIS_CONTRADICTION","HEMATURIA_REVIEW","MEDICATION_TIMING_UNKNOWN","CONFIRMATION_INCOMPLETE","MARKED_ALBUMINURIA_REVIEW","EXTERNAL_RISK_THRESHOLD_UNRESOLVED"})
    return {"patient_id":snapshot["patient_id"],"as_of_at":snapshot["as_of_at"],"policy_profile":policy.profile,
            "clinical_approval":False,"ckd_evidence_status":status,"chronicity_status":chronicity,
            "aki_evidence_status":"possible_or_documented" if possible_aki else "timing_unresolved" if uncertain else "not_established_in_available_records",
            "possible_aki":possible_aki,"urgent_review":bool(urgent),"clinical_review_needed":clinical,"referral_review_reasons":sorted(set(referral)),
            "findings":findings}
