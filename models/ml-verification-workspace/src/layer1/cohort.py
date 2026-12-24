import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pandera.pandas as pa

from .rules import g, jsn, persist


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def verify(root):
    for name, expected in json.loads((root / "manifest.json").read_text()).items():
        path = (root / name).resolve()
        require(
            path.is_relative_to(root.resolve()) and digest(path) == expected,
            "Dataset changed: " + name,
        )
    return digest(root / "manifest.json")


BASE = [
    "gender",
    "age",
    "SBP",
    "BMI",
    "Hb",
    "Alb",
    "Cr",
    "UPCR",
    "hypertension",
    "prevalence of CVD",
    "diabetes",
    "use of RAASi",
    "use of CCB",
    "use of diuretics",
    "urinary occult blood",
]


def baseline(b):
    b = b.set_index("member_key", verify_integrity=True)[BASE].apply(
        pd.to_numeric, errors="raise"
    )
    require(b.index.notna().all() and not np.isinf(b.values).any(), "Invalid baseline")
    require(
        (b.age >= 18).all() and b.gender.isin([1, 2]).all() and (b.Cr > 0).all(),
        "Invalid demographics/Cr",
    )
    for k in BASE[8:14]:
        require(b[k].isin([0, 1]).all(), "Invalid binary " + k)
    for k in ["SBP", "BMI", "Hb", "Alb"]:
        require((b[k].dropna() > 0).all(), "Invalid " + k)
    require((b.UPCR.dropna() >= 0).all(), "Negative UPCR")
    return b


def cohort(root, out):
    read = lambda name: pd.read_csv(root / (name + ".csv"))
    b = baseline(read("clinical/baseline")).sort_index()
    h = read("clinical/history").sort_values(["member_key", "visit_month"])
    pa.DataFrameSchema(
        {
            "member_key": pa.Column(nullable=False),
            "visit_month": pa.Column(int, pa.Check.isin([0, 6, 12])),
            "egfr": pa.Column(float, pa.Check.gt(0)),
        },
        unique=["member_key", "visit_month"],
    ).validate(h)
    w = h.pivot(index="member_key", columns="visit_month", values="egfr")
    require(
        w.index.equals(b.index)
        and list(w) == [0, 6, 12]
        and np.isfinite(w.values).all(),
        "Incomplete history",
    )
    require(b.index.str.fullmatch("R[0-9]+").all(), "Nonclinical key")
    require(
        np.allclose(jsn(b.Cr, b.age, b.gender), w[0], rtol=0, atol=1e-6),
        "Baseline equation mismatch",
    )
    y = (
        read("outcomes/targets")
        .set_index("member_key", verify_integrity=True)
        .sort_index()
    )
    require(y.index.equals(b.index), "Label alignment")
    s = (
        read("outcomes/source_events")
        .set_index("member_key", verify_integrity=True)
        .loc[b.index]
    )
    d = s["CKD progression_duration"]
    ev = s["CKD progression"].eq(1)
    first = np.fmin(
        s["50%eGFR_duration"].where(s["50%eGFR_reached"] == 1),
        s.RRT_duration.where(s.RRT == 1),
    )
    require(
        np.array_equal(ev, first.notna()) and np.allclose(first[ev], d[ev]),
        "Component events disagree",
    )
    require(
        (d > 12).all()
        and y.time_months.eq((d - 12).clip(upper=12)).all()
        and y.event.eq((ev & (d <= 24)).astype(int)).all(),
        "Wrong landmark targets",
    )
    h["years"] = h.visit_month / 12
    h["g_category"] = h.egfr.map(g)
    h["a_category"] = "unknown"
    h["risk_grid"] = "unknown"
    h["chronicity_at_landmark"] = h.member_key.map(
        w.apply(lambda v: persist([0, 6, 12], v.values < 60), axis=1)
    )
    h.to_csv(out / "clinical_timeline.csv", index=False)
    read("audit/cohort").to_csv(out / "eligibility.csv", index=False)
    return b, h, y
