"""All clinical predictors are constructed from known baseline and scheduled records."""

import numpy as np
import pandas as pd

from ..layer1.cohort import require
from .lmm import fit_lmm, trajectory

CANONICAL = "canonical-v2"
LEGACY = "legacy-v1"
SOURCE = {
    "gender": "sex_code", "age": "age", "SBP": "sbp", "BMI": "bmi",
    "Hb": "hemoglobin", "Alb": "albumin", "Cr": "creatinine", "UPCR": "upcr",
    "hypertension": "hypertension", "prevalence of CVD": "cvd",
    "diabetes": "diabetes", "use of RAASi": "raasi", "use of CCB": "ccb",
    "use of diuretics": "diuretic", "urinary occult blood": "occult_blood",
}
ALIASES = {"baseline_age": "baseline_sex_code", "baseline_sex_code": "baseline_age"}


def canonical_state(prep):
    version = prep.get("schema_version", LEGACY)
    require(version in (LEGACY, CANONICAL), "Unknown schema version")
    med = prep["medians"]
    if version == LEGACY:
        require(list(med.index[:2]) == list(ALIASES), "Invalid legacy schema")
        med = med.rename(index=ALIASES)
    return med


def forest_input(x, prep, fields, forest):
    """Translate canonical labels at the model boundary without moving values."""
    med = canonical_state(prep)
    require(x.columns.equals(med.index) and x.columns.is_unique, "Canonical order mismatch")
    require(fields == list(forest.feature_names_in_) and fields in prep["modes"].values(),
            "Forest schema mismatch")
    if prep.get("schema_version", LEGACY) == LEGACY:
        x = x.rename(columns=ALIASES)
    result = x.loc[:, fields]
    require(np.isfinite(result.values).all(), "Nonfinite forest input")
    return result


def screen(f):
    require(not np.isinf(f.values).any(), "Infinite candidate")
    missing = f.isna().sum().to_dict()
    med = f.median()
    x = f.fillna(med)
    corr = x.corr(method="spearman").abs()
    modes, dropped = {}, {}
    for mode in ["core37", "expanded", "compact", "without_lmm"]:
        fields = list(x.columns[:37] if mode == "core37" else x.columns)
        if mode == "without_lmm":
            fields = [s for s in fields if s not in
                      ("lmm_intercept", "lmm_slope_year", "slope_sd", "residual_rmse")]
        if mode == "compact":
            priority = [s for s in ("egfr_m12", "lmm_slope_year", "baseline_upcr") if s in fields]
            fields = list(dict.fromkeys(priority + fields))
        keep = []
        reasons = {s: "outside feature family" for s in x if s not in fields}
        for k in fields:
            if pd.isna(med[k]):
                reasons[k] = "entirely missing"
            elif x[k].nunique() <= 1:
                reasons[k] = "constant"
            else:
                exact = next((a for a in keep if np.array_equal(x[k], x[a])), None)
                rank = next((a for a in keep if corr.at[k,a] >=
                             (0.95 if mode == "compact" else 0.999999999)), None)
                if exact:
                    reasons[k] = "exact duplicate of " + exact
                elif rank:
                    reasons[k] = "rank redundant with " + rank
                else:
                    keep.append(k)
        modes[mode], dropped[mode] = keep, reasons
    return dict(schema_version=CANONICAL, medians=med, modes=modes, dropped=dropped,
                missing=missing, unsupported=med.index[med.isna()].tolist()), x, corr


def engineer(b, h, m):
    w = h.pivot(index="member_key", columns="visit_month", values="egfr").loc[b.index]
    require(
        list(w) == [0, 6, 12] and np.isfinite(w.values).all() and (w.values > 0).all(),
        "Unsupported model schedule",
    )
    f = b.loc[:, list(SOURCE)].rename(columns=SOURCE).add_prefix("baseline_")
    f["baseline_log1p_upcr"] = np.log1p(b.UPCR)
    f["baseline_upcr_missing"] = b.UPCR.isna().astype(int)
    f["baseline_sbp_missing"] = b.SBP.isna().astype(int)
    f["baseline_diabetes_and_htn"] = b.diabetes * b.hypertension
    for t in w:
        f["egfr_m" + str(t)] = w[t]
    f["egfr_change_12m"] = w[12] - w[0]
    f["egfr_change_pct"] = 100 * f.egfr_change_12m / w[0]
    f["egfr_change_recent_6m"] = w[12] - w[6]
    v = w.to_numpy()
    bands = np.digitize(v, [15, 30, 45, 60, 90])
    f["egfr_sd"] = v.std(axis=1, ddof=0)
    diag = pd.DataFrame([trajectory(m, [0, 0.5, 1], y) for y in v], index=w.index)
    f["lmm_slope_year"] = diag.lmm_slope_year
    f["recent_drop_gt20pct"] = (w[12] < 0.8 * w[6]).astype(int)
    f["repeated_low_egfr"] = ((w[12] < 60) & (w[6] < 60)).astype(int)
    f["g_band_m12"] = bands[:, 2]
    f["g_band_worsened"] = (bands[:, 2] < bands[:, 0]).astype(int)
    f["egfr_min"] = v.min(axis=1)
    f["egfr_max"] = v.max(axis=1)
    f["egfr_mean"] = v.mean(axis=1)
    f["egfr_max_drop_pct"] = np.maximum(0, 100 * (1 - v[:, 1:] / v[:, :-1]).max(axis=1))
    f["g_transition_count"] = (np.diff(bands, axis=1) != 0).sum(axis=1)
    f["egfr_below60_count"] = (v < 60).sum(axis=1)
    require(len(f.columns) == 37, "Core feature count")
    f["lmm_intercept"] = diag.intercept
    f["slope_sd"] = diag.slope_sd
    f["residual_rmse"] = diag.residual_rmse
    f["recent_annualized"] = 2 * (w[12] - w[6])
    f["early_annualized"] = 2 * (w[6] - w[0])
    f["slope_difference"] = f.recent_annualized - f.early_annualized
    f["egfr_cv"] = f.egfr_sd / f.egfr_mean
    f["observation_count"] = w.count(axis=1)
    dates = np.asarray(w.columns)
    f["span_months"] = dates[-1] - dates[0]
    f["max_gap_months"] = np.diff(dates).max()
    f["staleness_months"] = 12 - dates[-1]
    f["fraction_declining"] = (np.diff(v, axis=1) < 0).mean(axis=1)
    require(
        len(f.columns) == 49 and not np.isinf(f.values).any(),
        "Feature construction error",
    )
    return f, diag


def fit_features(b, h):
    m = fit_lmm(h)
    f, diag = engineer(b, h, m)
    state, x, corr = screen(f)
    state["lmm"] = m
    return state, x, diag, corr


def transform(b, h, prep):
    f, d = engineer(b, h, prep["lmm"])
    med = canonical_state(prep)
    require(f.columns.equals(med.index), "Feature schema mismatch")
    x = f.fillna(med)
    require(np.isfinite(x.loc[:, med.notna()].values).all(), "Nonfinite transformed values")
    return x, d
