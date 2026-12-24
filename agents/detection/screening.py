"""Draft risk-indication assessment for the Stage A synthetic contract.

DET-SCR-001 through DET-SCR-004. Does not decide test completion, overdue
status, CKD diagnosis, prediction eligibility, urgency or patient routing.
"""
from __future__ import annotations

from calendar import monthrange
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from zoneinfo import ZoneInfo

from .data_loader import ROOT, read_json
from .snapshot_builder import timestamp

POLICY_PATH = ROOT / "config" / "Policy_Profiles.json"
PAIR = ("eGFR", "uACR")
ACTIVE = {"active", "relapse", "recurrence"}
RISK_CONDITIONS = {"SYN:HTN", "SYN:CVD", "SYN:HF", "SYN:STRUCTURAL_DISEASE",
                   "SYN:RECURRENT_STONES", "SYN:SLE", "SYN:VASCULITIS", "SYN:HIV"}
RISK_FACTS = {"SYN:HEREDITARY_RENAL_DISEASE", "SYN:NEPHROTOXIC_EXPOSURE", "SYN:HIGH_RISK_REGION"}
MEDICATIONS = {"SYN:LITHIUM", "SYN:CALCINEURIN_INHIBITOR", "SYN:NSAID"}
VERIFIED_RISK = "SYN:VERIFIED_CLINICIAN"


@dataclass(frozen=True)
class ScreeningPolicy:
    profile: str
    version: str
    adult_min_age: int
    t1_years: int
    annual_diabetes_pair: bool
    nice: bool
    medication_gfr_months: int | None
    clinical_approval: bool = False


def load_screening_policy(profile: str | None = None, path: str | Path = POLICY_PATH) -> ScreeningPolicy:
    """Resolve only screening settings from an explicitly selected draft profile."""
    doc = read_json(path)
    name = profile if profile is not None else doc["default_profile"]
    profiles = doc["policies"]

    def resolve(key, chain=()):
        if key in chain or key not in profiles:
            raise ValueError(f"Invalid policy inheritance: {key}")
        current = profiles[key]
        base = current.get("base")
        return {**(resolve(base, chain+(key,)) if base else {}), **current}

    raw = resolve(name)
    adult, years = raw["adult_min_age"], raw["t1_years_since_onset"]
    interval = raw.get("long_term_lithium_gfr_interval_calendar_months")
    annual = raw["annual_diabetes_pair"]
    if any(type(x) is not int or x <= 0 for x in (adult, years)) or type(annual) is not bool:
        raise ValueError("Invalid screening policy age/duration/annual settings")
    if interval is not None and (type(interval) is not int or interval <= 0):
        raise ValueError("Invalid medication monitoring interval")
    # This implementation cannot turn a draft into an approved clinical policy.
    if raw.get("clinical_approval") is not False:
        raise ValueError("Only unapproved draft screening profiles are supported")
    return ScreeningPolicy(name, doc["version"], adult, years, annual,
                           raw.get("diabetes_profile") == "NICE_not_ADA_duration", interval)


def date_range(value, precision=None):
    """Return earliest/latest possible calendar dates, without inventing a day."""
    if isinstance(value, dict):
        precision, value = value.get("precision"), value.get("value")
    if not isinstance(value, str) or precision == "unknown":
        return None
    try:
        if precision == "year" or len(value) == 4:
            y = int(value[:4])
            return date(y,1,1), date(y,12,31)
        if precision == "month" or len(value) == 7:
            y,m = map(int,value[:7].split("-"))
            return date(y,m,1), date(y,m,monthrange(y,m)[1])
        d = date.fromisoformat(value) if len(value)==10 else timestamp(value).date()
        return d,d
    except (TypeError, ValueError):
        return None


def anniversary(d, years):
    y=d.year+years
    return date(y,d.month,min(d.day,monthrange(y,d.month)[1]))


def duration_met(value, today, years, precision=None):
    bounds=date_range(value,precision)
    if not bounds or bounds[0]>today:
        return None
    earliest, latest = (anniversary(d,years) for d in bounds)
    return True if today>=latest else False if today<earliest else None


def evaluate_screening(snapshot: dict, policy: ScreeningPolicy) -> dict:
    """Return indication facts for downstream lab-gap/monitoring modules.

    No access to manifest, expected decisions, scenario IDs, or excluded events.
    'not_indicated_in_record' is not a no-action or healthy determination.
    """
    patient=snapshot["patient"]
    today=timestamp(snapshot["as_of_at"]).astimezone(ZoneInfo(patient["care_timezone"])).date()
    tables=snapshot["tables"]
    evidence=[]
    unknown=[]
    flags=[]
    required=set()
    recurrence={}
    reasons=[]
    t1=[]
    age=duration_met(patient.get("birth_date"),today,policy.adult_min_age,patient.get("birth_date_precision"))

    def finding(rule,code,rows=()):
        evidence.append({"rule_id":rule,"code":code,
                         "event_ids":sorted({r["event_id"] for r in rows})})

    def indicate(rule,code,rows,tests=PAIR,interval=None):
        required.update(tests)
        reasons.append(code)
        finding(rule,code,rows)
        if interval is not None:
            for t in tests:
                recurrence[t]=min(recurrence.get(t,interval),interval)

    conditions=tables.get("conditions",[])
    active=[r for r in conditions if r.get("verification_status")=="confirmed" and r.get("clinical_status") in ACTIVE]
    known_ckd=any(r.get("code")=="SYN:CKD" for r in active)
    contexts=tables.get("clinical_contexts",[])
    special=[]
    if age is False: special.append("PEDIATRIC_REVIEW")
    if age is None: unknown.append("AGE_UNKNOWN")
    if patient.get("deceased_status") is True: special.append("DECEASED_REVIEW")
    for row in contexts:
        for key,value,code in [("pregnancy_status",True,"PREGNANCY_REVIEW"),
                              ("dialysis_status","receiving","DIALYSIS_REVIEW"),
                              ("transplant_status","recipient","TRANSPLANT_REVIEW"),
                              ("conservative_care",True,"CONSERVATIVE_CARE_REVIEW")]:
            if row.get(key)==value: special.append(code)
        if row.get("akd_aki_status") in {"active_suspected","documented"}:
            flags.append("ACUTE_CONTEXT_REVIEW")
        if any(row.get(k) in {None,"unknown"} for k in ("pregnancy_status","dialysis_status","transplant_status","conservative_care")):
            unknown.append("SPECIAL_CONTEXT_UNKNOWN")

    risk_conds=RISK_CONDITIONS | ({"SYN:GOUT"} if policy.nice else set())
    for row in conditions:
        code=row.get("code")
        if code not in risk_conds | {"SYN:T1D","SYN:T2D","SYN:DIABETES","SYN:AKI","SYN:CKD"}:
            continue
        verified=row.get("verification_status")
        if verified in {"refuted","entered_in_error"}: continue
        if verified!="confirmed":
            unknown.append("UNCONFIRMED_RISK_CONDITION");continue
        if code=="SYN:AKI" and row.get("clinical_status") in ACTIVE | {"resolved"}:
            indicate("DET-SCR-001","PRIOR_OR_CURRENT_AKI",[row])
            flags.append("POST_AKI_OR_ACUTE_REVIEW")
        elif row in active:
            if code in risk_conds:
                indicate("DET-SCR-001",code,[row])
            elif code in {"SYN:T1D","SYN:T2D","SYN:DIABETES"}:
                dtype=row.get("diabetes_type")
                if dtype=="T2" and code!="SYN:T1D":
                    indicate("DET-SCR-002","DIABETES_ANNUAL_REQUIRED",[row],interval=12 if policy.annual_diabetes_pair else None)
                elif dtype=="T1" and code!="SYN:T2D":
                    met=duration_met(row.get("onset_at"),today,policy.t1_years)
                    state="T1_ANNUAL_REQUIRED" if met is True else "NOT_YET_ELIGIBLE" if met is False else "DURATION_UNKNOWN"
                    t1.append(state)
                    if met is True:
                        indicate("DET-SCR-003",state,[row],interval=12 if policy.annual_diabetes_pair else None)
                    elif policy.nice:
                        indicate("DET-SCR-003","NICE_DIABETES_BASELINE",[row])
                    else:
                        finding("DET-SCR-003",state,[row])
                        if met is None: unknown.append(state)
                else:
                    unknown.append("DIABETES_TYPE_UNKNOWN_OR_CONFLICT")
        elif row.get("clinical_status") in {None,"unknown"}:
            unknown.append("RISK_ACTIVITY_UNKNOWN")

    for row in tables.get("risk_facts",[]):
        code=row.get("details_code")
        if code in RISK_FACTS and row.get("status") is True:
            if row.get("verified_by")==VERIFIED_RISK:
                indicate("DET-SCR-001",code,[row])
            else:
                unknown.append("UNVERIFIED_EXPOSURE_OR_HISTORY")
        elif row.get("status") is None:
            unknown.append("RISK_HISTORY_UNKNOWN")
    for row in contexts:
        if row.get("akd_aki_status")=="recovered":
            indicate("DET-SCR-001","RECOVERED_AKI",[row])
            flags.append("POST_AKI_REVIEW")

    for row in tables.get("assessment_markers",[]):
        if row.get("marker_kind")=="hematuria" and row.get("chronicity_supported") is True:
            indicate("DET-SCR-001","DOCUMENTED_PERSISTENT_HEMATURIA",[row])
            flags.append("CLINICAL_CAUSE_REVIEW")

    if policy.nice and policy.medication_gfr_months is not None:
        for row in tables.get("medications",[]):
            if row.get("drug_code") not in MEDICATIONS: continue
            if row.get("status")=="reported_taking" and row.get("chronic_use") is True:
                indicate("DET-SCR-004","MEDICATION_MONITORING_REVIEW",[row],("eGFR",),policy.medication_gfr_months)
            elif row.get("status")!="stopped":
                unknown.append("MEDICATION_EXPOSURE_UNCERTAIN")

    # Conservative record-based negative status requires explicit reviewed
    # risk history AND diagnosis coverage, never simply an empty diagnosis list.
    reviewed=any(r.get("details_code")=="SYN:REVIEWED_OTHER_CKD_RISKS" and
                 r.get("status") is False and r.get("verified_by")==VERIFIED_RISK
                 for r in tables.get("risk_facts",[]))
    covered=any(r.get("domain")=="diagnoses" and
                r.get("completeness")=="verified_complete_for_source" and
                r.get("external_records_status")=="not_applicable" and
                (date_range(r.get("start_at")) or (date.max,))[0]<=today and
                (date_range(r.get("end_at")) or (date.min,))[-1]>=today
                for r in tables.get("coverage",[]))
    if snapshot.get("review_tables",{}).get("conditions") or snapshot.get("review_tables",{}).get("risk_facts"):
        unknown.append("QUARANTINED_RISK_EVIDENCE")
    if not reviewed or not covered:
        unknown.append("RISK_HISTORY_INCOMPLETE")

    # A confirmed CKD record goes to monitoring assessment, regardless of
    # screening risk. Neither this nor alternative context determines ML eligibility.
    if known_ckd:
        pathway="known_ckd_monitoring"
    else:
        pathway="adult_risk_screening"
    if special: pathway="alternative_context_review"
    elif age is None or "SPECIAL_CONTEXT_UNKNOWN" in unknown: pathway="context_clarification"
    indication="indicated" if required else "unknown" if unknown else "not_indicated_in_record"
    if any(r.get("status")=="disenrolled" for r in tables.get("enrollments",[])):
        flags.append("ENROLLMENT_REVIEW")
    ordinary_scope=(pathway=="adult_risk_screening" and not ({"ACUTE_CONTEXT_REVIEW","ENROLLMENT_REVIEW"} & set(flags)))
    return {
        "patient_id":snapshot["patient_id"],"as_of_at":snapshot["as_of_at"],
        "policy_profile":policy.profile,"policy_version":policy.version,"clinical_approval":False,
        "adult_status":"adult" if age is True else "child" if age is False else "unknown",
        "pathway":pathway,"documented_active_ckd":known_ckd,
        "ordinary_screening_scope":ordinary_scope,
        "risk_indication":indication,"indicated_tests":[t for t in PAIR if t in required],
        "routine_interval_months":recurrence,"t1_duration_status":sorted(set(t1)),
        "risk_reasons":sorted(set(reasons)),"review_reasons":sorted(set(unknown+special+flags)),
        "evidence":sorted(evidence,key=lambda r:(r["rule_id"],r["code"],r["event_ids"])),
    }
