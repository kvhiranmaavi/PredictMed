"""Semantic validation of visible facts; no diagnosis, harmonization or prediction."""
from __future__ import annotations

from collections import defaultdict
from decimal import Decimal, InvalidOperation
from typing import Mapping

# These unit allowlists describe the supplied local synthetic code map, not
# approved real-world lab interchange or clinical reference ranges.
UNITS = {
    "SYN:EGFR":{"mL/min/1.73m2","mL/min/1.73 m2"},
    "SYN:SCR":{"mg/dL","µmol/L","umol/L"},
    "SYN:UACR":{"mg/g","mg/mmol"},
    "SYN:UPCR":{"mg/g","mg/mmol"},
    "SYN:URINE_ALBUMIN":{"mg/dL","mg/L"},
    "SYN:URINE_CREATININE":{"mg/dL","mmol/L"},
    "SYN:HB":{"g/dL"}, "SYN:SERUM_ALBUMIN":{"g/dL"},
    "SYN:URINE_OCCULT_BLOOD":{"ordinal"}, "SYN:UO_RATE":{"mL/kg/h"},
}
NUMERIC = set(UNITS) - {"SYN:URINE_OCCULT_BLOOD"}
FINAL = {"final","corrected","amended"}
CLINICAL_UNITS = {"SYN:BMI":{"kg/m2"},"SYN:SBP":{"mm[Hg]"},"SYN:EXTERNAL_KFRE_5Y":{"%"}}


def issue(code: str, refs: list[str], message: str, severity: str = "review") -> dict:
    return {"code":code,"severity":severity,"event_ids":sorted(set(refs)),"message":message}


def number(value):
    if isinstance(value,bool) or value is None:
        return None
    try:
        d = Decimal(str(value))
        return d if d.is_finite() else None
    except (InvalidOperation,ValueError,TypeError):
        return None


def validate_visible(tables: Mapping[str,list[dict]], events: Mapping[str,dict]) -> tuple[list[dict],dict[str,str]]:
    """Return findings and per-observation usability, retaining raw evidence.

    'accepted' means basic structural/semantic checks only, not clinical validity.
    'bounded' is usable only as an interval, never an exact model value.
    """
    findings, states = [], {}
    labs = tables.get("lab_observations",[])
    by_observation = defaultdict(list)
    for row in labs:
        by_observation[row["observation_id"]].append(row)

    def flag(row, code, msg, state="invalid"):
        eid = row["event_id"]
        findings.append(issue(code,[eid],msg,"warning" if state=="limited" else "review"))
        if states.get(eid) != "invalid":
            states[eid] = state

    for row in labs:
        eid, code = row["event_id"], row.get("code")
        states[eid] = "accepted"
        if any(row.get(k) != events[eid].get(k) for k in ("effective_at","received_at","available_at")):
            flag(row,"ENVELOPE_TIME_MISMATCH","Observation times disagree with canonical event envelope.")
        if events[eid].get("validation_state") != "accepted":
            flag(row,"SOURCE_QUARANTINED","Source did not accept observation.")
        if row.get("status") not in FINAL:
            flag(row,"NONFINAL_RESULT","Preliminary, rejected or other non-final result cannot complete routine testing.","limited" if row.get("status")=="preliminary" else "invalid")
        if code not in UNITS:
            flag(row,"UNKNOWN_ANALYTE","No approved synthetic unit mapping for analyte.")
        elif row.get("raw_unit") not in UNITS[code]:
            flag(row,"MISSING_OR_UNSUPPORTED_UNIT","Raw unit absent or not in synthetic analyte allowlist.")
        if code in NUMERIC:
            value=number(row.get("result_value"))
            if row.get("comparator")=="interval":
                lo,hi=number(row.get("bound_low")),number(row.get("bound_high"))
                if lo is None or hi is None or lo<0 or hi<lo:
                    flag(row,"INVALID_INTERVAL","Missing, negative or reversed bounds.")
                elif states[eid]=="accepted":
                    states[eid]="bounded"
            elif value is None:
                flag(row,"MISSING_OR_NONFINITE_VALUE","No finite numeric result.")
            elif value<0:
                flag(row,"NEGATIVE_VALUE","Negative value not valid for this synthetic analyte.")
            elif code=="SYN:URINE_CREATININE" and value==0:
                flag(row,"ZERO_URINE_CREATININE","Cannot be used as a ratio denominator.")
            elif row.get("comparator") in {"lt","le","gt","ge","<","<=",">",">="} and states[eid]=="accepted":
                states[eid]="bounded"
            elif row.get("comparator") not in {"eq","=","lt","le","gt","ge","<","<=",">",">="}:
                flag(row,"UNKNOWN_COMPARATOR","Exact numeric interpretation not established.")
        if code=="SYN:URINE_OCCULT_BLOOD" and row.get("result_value") is None:
            flag(row,"MISSING_RESULT","No categorical result.")
        if code in {"SYN:UACR","SYN:UPCR","SYN:URINE_ALBUMIN","SYN:URINE_CREATININE"} and row.get("specimen_type")!="urine":
            flag(row,"SPECIMEN_MISMATCH","Urine analyte needs urine specimen context.")
        if code=="SYN:EGFR" and (not row.get("egfr_equation") or row.get("gfr_indexing")!="indexed_1.73m2"):
            flag(row,"GFR_METHOD_LIMITATION","Method or indexing not established for comparable or model use.","limited")
        if "invalid" in (row.get("quality_flags") or []):
            flag(row,"SOURCE_INVALID_FLAG","Raw source marked invalid.")
    groups=defaultdict(list)
    for row in labs:
        if row.get("specimen_id") and row.get("status") in FINAL:
            groups[(row["code"],row["specimen_id"])].append(row)
    for rows in groups.values():
        if len(rows)>1 and len({(str(r.get("result_value")),r.get("raw_unit"),r.get("comparator"),str(r.get("bound_low")),str(r.get("bound_high"))) for r in rows})>1:
            ids=[r["event_id"] for r in rows]
            findings.append(issue("CONFLICTING_SPECIMEN_RESULTS",ids,"Discordant final facts on the same sample; do not select or average."))
            for eid in ids: states[eid]="invalid"
    for row in labs:
        if row.get("code")!="SYN:UACR" or not row.get("derived_from"):
            continue
        sources=[str(ref) for ref in row["derived_from"]]
        refs=[by_observation.get(ref,[]) for ref in sources]
        if len(refs)!=2 or any(len(matches)!=1 for matches in refs):
            flag(row,"DERIVATION_SOURCE_UNRESOLVED","Expected two uniquely visible source components.")
            continue
        pair=[matches[0] for matches in refs]
        specimens={x.get("specimen_id") for x in pair}
        if len(specimens)!=1 or None in specimens or row.get("specimen_id") not in specimens or any(x.get("specimen_type")!="urine" for x in pair) or {x["code"] for x in pair}!={"SYN:URINE_ALBUMIN","SYN:URINE_CREATININE"} or any(states[x["event_id"]]!="accepted" for x in pair):
            flag(row,"INVALID_DERIVED_PAIR","Derived ratio lacks two valid same-sample urine components.")
    for row in tables.get("clinical_observations",[]):
        eid=row["event_id"];states[eid]="accepted"
        if events[eid].get("validation_state")!="accepted":
            flag(row,"SOURCE_QUARANTINED","Source did not accept measurement.")
        if row.get("status") not in FINAL:
            flag(row,"NONFINAL_RESULT","Clinical measurement not final.","limited")
        if row.get("unit") not in CLINICAL_UNITS.get(row.get("code"),set()):
            flag(row,"MISSING_OR_UNSUPPORTED_UNIT","Unknown clinical measurement code or unit.")
        if number(row.get("value")) is None or number(row["value"])<0:
            flag(row,"INVALID_CLINICAL_VALUE","Clinical quantity missing or invalid.")
    return findings, states
