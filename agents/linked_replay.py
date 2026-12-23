"""Convert the 12 linked fictional ML fixtures to the existing Detection schema.

This is a scoped research-data adapter, not a clinical ingestion service.
No diagnoses, negative endpoint assertions, enrollment, specimen IDs or
CKD-EPI values are inferred from the sparse replay feed.
"""
import csv
import hashlib
import json
import math
import re
from datetime import date
from pathlib import Path
from agents.detection.data_loader import PatientDataLoader, read_json, DEFAULT_SCHEMA

SOURCE_PATHS = ("simulation/replay/patients.csv",
                "simulation/replay/laboratory_results.csv",
                "simulation/model_input/baseline.csv")
EXPECTED_KEYS = {f"B{i:03d}" for i in range(12)}
CODES = {"Cr": "SYN:SCR", "eGFR": "SYN:EGFR", "UACR": "SYN:UACR"}
UNITS = {"Cr": {"mg/dL", "umol/L"}, "eGFR": {"mL/min/1.73m2"}, "UACR": {"mg/g"}}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_csv(path):
    with path.open(newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def require(ok, message):
    if not ok:
        raise ValueError(message)


def day(value):
    require(bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", value)), "Expected ISO calendar date")
    return date.fromisoformat(value)


def end_of_day(value):
    day(value)
    return value + "T23:59:59+00:00"


def convert(root):
    root = Path(root)
    manifest = read_json(root/"manifest.json")
    for name in SOURCE_PATHS:
        require(manifest.get(name) == digest(root/name), "Replay file hash mismatch: " + name)
    patients, labs, baseline = [read_csv(root/name) for name in SOURCE_PATHS]
    for rows in (patients, labs, baseline):
        require(all(r["is_synthetic"] == "1" for r in rows), "Only synthetic fixtures accepted")
    for rows in (patients, baseline):
        require(len(rows) == 12 and {r["member_key"] for r in rows} == EXPECTED_KEYS,
                "Expected exactly the 12 linked replay cases")
    by_id = {p["member_key"]: p for p in patients}
    tables = {name: [] for name in read_json(DEFAULT_SCHEMA)["properties"]["tables"]["required"]}
    bundle = dict(schema_version="0.1.0-draft", data_origin="synthetic",
                  contract_status="provisional", tables=tables)
    for p in patients:
        require(p["gender"] in ("1","2") and day(p["birth_date"]) < day(p["prediction_date"]),
                "Invalid replay demographics")
        tables["patients"].append(dict(patient_id="SYN-REPLAY-"+p["member_key"],
             birth_date=p["birth_date"], birth_date_precision="day",
             sex_for_equation={"1":"male","2":"female"}[p["gender"]],
             deceased_status=None, care_timezone="UTC",
             missing_reasons={"deceased_status":"unknown_not_documented"}))
    seen = set()
    for r in labs:
        key, code, rid = r["member_key"], r["test_code"], r["record_id"]
        require(key in by_id and code in CODES and r["result_unit"] in UNITS[code],
                "Unsupported replay laboratory row")
        require(bool(re.fullmatch(r"[A-Za-z0-9_-]+", rid)) and rid not in seen,
                "Invalid or duplicate record ID")
        seen.add(rid)
        require(day(r["available_at"]) >= day(r["collected_at"]), "Invalid visibility dates")
        value = float(r["result_value"])
        require(math.isfinite(value) and value >= 0, "Invalid laboratory measurement")
        if code == "eGFR":
            require(r["reported_equation"] == "JSN2009", "Unrecognized replay equation")
        pid = "SYN-REPLAY-"+key
        eid = pid+"-E-"+rid
        available = end_of_day(r["available_at"])
        # Day-only fixture convention: the model's replay treats omitted status
        # as final. Retain no verified specimen or clinical context.
        row = dict(patient_id=pid, event_id=eid, observation_id=pid+"-L-"+rid,
                   code=CODES[code], result_value=value, raw_unit=r["result_unit"],
                   comparator="eq", status="final", specimen_id=None,
                   specimen_type="urine" if code=="UACR" else "unknown",
                   effective_at=r["collected_at"], received_at=available,
                   available_at=available, time_precision="date",
                   reported_or_derived="imported", quality_flags=[],
                   egfr_equation=r["reported_equation"] or None,
                   gfr_indexing="indexed_1.73m2" if code=="eGFR" else None,
                   assay_method=r["assay"] or None, performing_lab=None,
                   missing_reasons={"specimen_id":"unknown_not_documented",
                                    "performing_lab":"unknown_not_documented"})
        row["missing_reasons"].update({k:"unknown_not_documented" for k,v in row.items()
                                       if v is None and k not in row["missing_reasons"]})
        payload = {k:v for k,v in row.items() if k not in ("event_id","received_at","available_at")}
        payload_hash = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",",":"),
                                                 ensure_ascii=False,allow_nan=False).encode()).hexdigest()
        tables["lab_observations"].append(row)
        tables["events"].append(dict(patient_id=pid,event_id=eid,event_type="lab_observations",
            source_id="SYN:LINKED_REPLAY",resource_id=pid+"-R-"+rid,version_id="1",supersedes_id=None,
            effective_at=row["effective_at"],received_at=available,available_at=available,
            content_hash=payload_hash,validation_state="accepted"))
    require({r["member_key"] for r in labs} == EXPECTED_KEYS, "Missing replay patient labs")
    PatientDataLoader(bundle)
    crosswalk = {p["member_key"]:{"patient_id":"SYN-REPLAY-"+p["member_key"],
                                "prediction_date":p["prediction_date"],
                                "as_of_at":end_of_day(p["prediction_date"])} for p in patients}
    return bundle, crosswalk


def reconcile_scores(path, crosswalk):
    """Validate a saved independent replay result; it does not authorize scoring."""
    rows = read_csv(Path(path))
    require(len(rows)==len(crosswalk) and {r["member_key"] for r in rows}==set(crosswalk),
            "Replay score scope mismatch")
    result={}
    for r in rows:
        ref=crosswalk[r["member_key"]]
        require(r["is_synthetic"]=="1" and r["synthetic_only"].lower()=="true"
                and r["as_of"]==ref["prediction_date"], "Nonmatching synthetic score")
        # A withheld record must remain blank, not zero.
        raw=r["risk_12m"]
        score=float(raw) if raw.strip() else None
        require((score is None and r["eligibility"]!="research_scored") or
                (score is not None and math.isfinite(score) and 0<=score<=1
                 and r["eligibility"]=="research_scored"), "Invalid replay prediction state")
        result[r["member_key"]]={"research_only":True,"score_source":"saved_independent_model_replay",
            "model_eligibility":r["eligibility"],"research_risk_12m":score,
            "clinical_dispatch_authorized":False}
    return result
