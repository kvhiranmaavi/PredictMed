"""Long format adapter. Input dates are day-resolution, with an inclusive as-of date."""

import numpy as np
import pandas as pd
import pandera.pandas as pa

from .cohort import require
from .rules import a, g, grid, jsn, persist

UNITS = {
    "Cr": {"mg/dL": 1, "umol/L": 1 / 88.4, "mg/L": 0.1},
    "eGFR": {"mL/min/1.73m2": 1, "mL/min/{1.73_m2}": 1},
    "UACR": {"mg/g": 1, "mg/mmol": 1 / 0.11312},
    "UPCR": {"g/g": 1, "mg/g": 0.001},
    "urine_albumin": {"mg/L": 1, "mg/dL": 10},
    "urine_creatinine": {"g/L": 1, "mg/dL": 0.01},
    "glucose": {"mg/dL": 1, "mmol/L": 18.0156},
    "K": {"mmol/L": 1},
    "HbA1c": {"%": 1},
    "Hb": {"g/dL": 1, "g/L": 0.1},
    "Alb": {"g/dL": 1, "g/L": 0.1},
    "BUN": {"mg/dL": 1},
    "bicarbonate": {"mmol/L": 1},
}


def normalize(code, value, unit):
    if pd.isna(unit) or not str(unit).strip():
        return None, "missing_unit"
    u = str(unit).strip().replace("µ", "u").replace("μ", "u").replace("²", "2")
    if u not in UNITS.get(code, {}):
        return None, "incompatible_unit"
    try:
        x = float(value) * UNITS[code][u]
    except (ValueError, TypeError):
        return None, "invalid"
    if (
        not np.isfinite(x)
        or x < 0
        or (x == 0 and code not in ("UACR", "UPCR", "urine_albumin"))
    ):
        return None, "invalid"
    return x, "ok"


def anchors(end):
    """Start plus six calendar months, with the actual cutoff as final anchor."""
    end = pd.Timestamp(end)
    start = end - pd.DateOffset(years=1)
    return start, start + pd.DateOffset(months=6), end


def provenance(mode, *frames):
    require(mode in ("clinical", "simulation"), "Unsupported processing mode")
    for frame in frames:
        if frame is None:
            continue
        if mode == "simulation":
            require("is_synthetic" in frame and frame.is_synthetic.eq(1).fillna(False).all(),
                    "Expected exclusively tagged simulation records")
        else:
            require("is_synthetic" not in frame or frame.is_synthetic.eq(0).fillna(False).all(),
                    "Mixed or synthetic clinical input")
            if "assay" in frame:
                require(not frame.assay.eq("IDMS_simulated").any(), "Simulated assay in clinical input")
            if "source" in frame:
                require(not frame.source.eq("simulated_record").any(), "Simulated medication in clinical input")


def issuer(row):
    def value(name):
        item = row.get(name)
        return "" if pd.isna(item) else str(item).strip()
    return (value("hospital_id"), value("lab_id") or value("issuing_lab"))


def identity(row):
    def clean(key):
        value = row.get(key)
        return "" if pd.isna(value) else str(value).strip()
    sid = clean("specimen_id")
    if not sid:
        return None
    return (*issuer(row), sid)


def prepare(patients, labs, events=None, *, mode="clinical"):
    provenance(mode, patients, labs, events)
    pa.DataFrameSchema(
        {
            k: pa.Column(nullable=k in ["result_value", "result_unit"])
            for k in [
                "member_key",
                "record_id",
                "collected_at",
                "available_at",
                "test_code",
                "result_value",
                "result_unit",
            ]
        }
    ).validate(labs)
    require(
        patients.member_key.is_unique and patients.member_key.notna().all(),
        "Ambiguous patient identity",
    )
    require(set(labs.member_key) <= set(patients.member_key), "Unmapped laboratory ID")
    audit = []
    timeline = []
    members = []
    labs_by = dict(tuple(labs.groupby("member_key")))
    specimen_owners = {}
    invalid_owners = set()
    for p in patients.to_dict("records"):
        key = p["member_key"]
        end = pd.to_datetime(p.get("prediction_date"), errors="coerce")
        if pd.isna(end):
            members.append(dict(member_key=key, eligibility="data_review", reason="missing_prediction_date",
                                as_of=pd.NaT, event_flags="", flags="missing_prediction_date",
                                sudden_drop_review=False))
            continue
        start, midpoint, end = anchors(end)
        birth = pd.Timestamp(p["birth_date"])
        gender = p.get("gender", {"M": 1, "F": 2}.get(p.get("sex")))
        require(
            not pd.isna(end) and not pd.isna(birth) and gender in (1, 2),
            "Missing date or gender",
        )
        flags = set()
        if start < birth + pd.DateOffset(years=18):
            flags.add("underage")
        seen = {}
        specimen_values = {}
        values = {}
        dates = set()
        raw_count = 0
        ev = set()
        if events is not None:
            ev = set(
                events.loc[
                    (events.member_key == key)
                    & (pd.to_datetime(events.available_at) <= end)
                    & (pd.to_datetime(events.event_date) <= end),
                    "event_type",
                ]
            )
        for row in labs_by.get(key, labs.iloc[:0]).to_dict("records"):
            code = row["test_code"]
            date = pd.to_datetime(row["collected_at"], errors="coerce")
            known = pd.to_datetime(row["available_at"], errors="coerce")
            rec = dict(row, normalized=None, reason="ok")
            if (pd.notna(known) and known > end) or (pd.notna(date) and date > end):
                # No future record, identifier, count or value is exposed to scoring.
                continue
            audit.append(rec)
            if pd.isna(date) or pd.isna(known) or known < date:
                rec["reason"] = "bad_date"
                flags.add("bad_date")
                continue
            if date > end or date < start:
                rec["reason"] = "outside_window"
                continue
            if row.get("result_status", "final") not in ["final", "corrected"]:
                rec["reason"] = "unconfirmed"
                continue
            dates.add(date)
            raw_count += int(code == "eGFR")
            x, status = normalize(code, row["result_value"], row["result_unit"])
            rec["reason"] = status
            rec["normalized"] = x
            if status != "ok":
                flags.add(status)
                continue
            if code == "Cr" and str(row.get("assay")) not in [
                "IDMS",
                "IDMS_simulated",
                "IDMS_traceable",
            ]:
                flags.add("assay_unknown")
                rec["reason"] = "assay_unknown"
                continue
            if (code == "Cr" and x > 25) or (code == "eGFR" and x > 200):
                flags.add("extreme_review")
                rec["reason"] = "extreme_review"
            specimen = identity(row)
            if specimen:
                owner = specimen_owners.setdefault(specimen, (key, date))
                if owner != (key, date):
                    invalid_owners.update([owner[0], key])
                    flags.add("specimen_conflict")
                    rec["reason"] = "specimen_conflict"
                    continue
                measurement = (specimen, code)
                if measurement in specimen_values and specimen_values[measurement] != x:
                    flags.add("specimen_conflict")
                specimen_values[measurement] = x
            token = (date, code)
            value = (
                x,
                str(row.get("reported_equation")) if code == "eGFR" else "",
                specimen,
            )
            rid = (issuer(row), row["record_id"])
            if rid in seen and seen[rid] != (token, value):
                flags.add("conflict")
                rec["reason"] = "conflict"
                values[token] = values[seen[rid][0]] = None
                continue
            seen[rid] = (token, value)
            if token in values:
                if values[token] == value:
                    flags.add("duplicate")
                    rec["reason"] = "duplicate"
                else:
                    flags.add("conflict")
                    rec["reason"] = "conflict"
                    values[token] = None
            else:
                values[token] = value
        series = []
        for date in sorted(dates):

            def get(code):
                return (values.get((date, code)) or (None, None, None))[0]

            age = (
                date.year
                - birth.year
                - int((date.month, date.day) < (birth.month, birth.day))
            )
            cr = get("Cr")
            reported = get("eGFR")
            u = get("UACR")
            eq = (values.get((date, "eGFR")) or ("", "unknown"))[1]
            if (
                u is None
                and get("urine_albumin") is not None
                and get("urine_creatinine")
                and values[date, "urine_albumin"][2]
                == values[date, "urine_creatinine"][2]
                and "specimen_id" in labs
            ):
                spec = values[date, "urine_albumin"][2]
                if spec is not None:
                    u = get("urine_albumin") / get("urine_creatinine")
            if age < 18:
                flags.add("underage")
                val = None
                how = "outside_scope"
            elif cr is not None:
                val = float(jsn(cr, age, gender))
                how = "recalculated_JSN"
                if (
                    eq == "JSN2009"
                    and reported is not None
                    and abs(val - reported) > max(1, 0.03 * val)
                ):
                    flags.add("equation_disagreement")
            elif eq == "JSN2009" and reported is not None:
                val = reported
                how = "reported_JSN"
            else:
                val = None
                how = "no_comparable_egfr"
                if reported is not None:
                    flags.add("incompatible_equation")
            series.append(
                dict(
                    member_key=key,
                    date=date,
                    age=age,
                    gender=gender,
                    creatinine=cr,
                    reported_egfr=reported,
                    reported_equation=eq,
                    egfr=val,
                    method=how,
                    uacr=u,
                    upcr=get("UPCR"),
                    g_category=g(val),
                    a_category=a(u),
                    risk_grid=grid(g(val), a(u)),
                )
            )
        timeline.extend(series)
        good = [s for s in series if s["egfr"] is not None]
        ur = [s for s in series if s["uacr"] is not None]
        acute = "AKI" in ev
        chronic = persist(
            [s["date"] for s in good], [s["egfr"] < 60 for s in good], acute
        )
        album = persist([s["date"] for s in ur], [s["uacr"] >= 30 for s in ur], acute)
        observed = {s["date"] for s in good}
        required = {start, midpoint, end}
        drops = [100 * (1 - y["egfr"] / x["egfr"]) for x, y in zip(good, good[1:])]
        safety = bool(drops and max(drops) > 20)
        if "underage" in flags or ev & {"dialysis", "transplant"}:
            status = "outside_scope"
        elif acute or safety or flags & {"extreme_review", "equation_disagreement"}:
            status = "clinical_review"
        elif flags - {"duplicate"}:
            status = "data_review"
        elif not required.issubset(observed):
            status = "insufficient_or_irregular_schedule"
        else:
            status = "schedule_ready"
        causes = []
        if "underage" in flags:
            causes.append("unsupported_age")
        causes.extend(sorted(ev & {"dialysis", "transplant", "AKI"}))
        labels = {"invalid": "invalid_laboratory_result", "assay_unknown": "unverified_assay",
                  "incompatible_equation": "unsupported_egfr_equation", "conflict": "conflicting_results"}
        causes.extend(labels.get(f, f) for f in sorted(flags - {"duplicate", "underage"}))
        if safety:
            causes.append("sudden_drop_review")
        if not required.issubset(observed):
            causes.append("missing_historical_measurements")
            if not observed or min(observed) > start or max(observed) < end:
                causes.append("insufficient_observation_duration")
            causes.append("required_result_unavailable_as_of_cutoff")
        members.append(
            dict(
                reason="|".join(causes),
                member_key=key,
                eligibility=status,
                event_flags="|".join(sorted(ev)),
                flags="|".join(sorted(flags)),
                n_egfr=len(good),
                visible_raw_egfr=raw_count,
                n_uacr=len(ur),
                egfr_chronicity=chronic,
                uacr_chronicity=album,
                sudden_drop_review=safety,
                as_of=end,
            )
        )
    for member in members:
        if member["member_key"] in invalid_owners:
            if member["eligibility"] != "outside_scope":
                member["eligibility"] = "data_review"
            member["reason"] = "specimen_conflict"
            member["flags"] = "|".join(sorted(set(filter(None, member["flags"].split("|"))) | {"specimen_conflict"}))
    tl = pd.DataFrame(timeline) if timeline else pd.DataFrame(
        columns=["member_key", "date", "egfr", "uacr", "upcr", "method"])
    log = pd.DataFrame(audit) if audit else pd.DataFrame(
        columns=[*labs.columns, "normalized", "reason"])
    frames = tl, pd.DataFrame(members), log
    if mode == "simulation":
        for frame in frames:
            frame["is_synthetic"] = 1
    return frames


def model_history(timeline, member):
    require(
        member.eligibility == "schedule_ready",
        "Not eligible for fixed-schedule inference",
    )
    dates = anchors(member.as_of)
    rows = timeline[timeline.member_key == member.member_key].set_index("date")
    return pd.DataFrame(
        [
            dict(
                member_key=member.member_key,
                visit_month=m,
                years=m / 12,
                egfr=rows.loc[date, "egfr"],
            )
            for m, date in zip((0, 6, 12), dates)
        ]
    )
