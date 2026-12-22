"""Create 37 candidate inputs without reading outcomes."""

from .layer1.classify import g_band, repeated_low
import pandas as pd
import numpy as np


def engineer(baseline, observations, slope):
    eligible_ids = observations.index
    names = {
        "age": "age",
        "gender": "sex_code",
        "SBP": "sbp",
        "BMI": "bmi",
        "Hb": "hemoglobin",
        "Alb": "albumin",
        "Cr": "creatinine",
        "UPCR": "upcr",
        "hypertension": "hypertension",
        "diabetes": "diabetes",
        "prevalence of CVD": "cvd",
        "use of RAASi": "raasi",
        "use of CCB": "ccb",
        "use of diuretics": "diuretic",
    }
    features = (
        baseline.loc[eligible_ids, list(names)]
        .rename(columns=names)
        .add_prefix("baseline_")
    )
    assert (features.baseline_upcr.dropna() >= 0).all()
    features["baseline_log1p_upcr"] = np.log1p(features.baseline_upcr)
    for m in observations:
        features["egfr_m" + str(m)] = observations[m]
    features["egfr_change_12m"] = observations[12] - observations[0]
    features["egfr_change_pct"] = 100 * features.egfr_change_12m / observations[0]
    features["egfr_change_recent_6m"] = observations[12] - observations[6]
    features["egfr_sd"] = observations.std(axis=1)
    features["lmm_slope_year"] = slope
    features["recent_drop_gt20pct"] = (observations[12] < 0.8 * observations[6]).astype(
        int
    )
    features["repeated_low_egfr"] = repeated_low(observations)
    features["g_band_m12"] = g_band(observations[12])
    features["g_band_worsened"] = (
        g_band(observations[12]) < g_band(observations[0])
    ).astype(int)
    features["baseline_occult_blood"] = baseline.loc[
        eligible_ids, "urinary occult blood"
    ]
    features["baseline_upcr_missing"] = features.baseline_upcr.isna().astype(int)
    features["baseline_sbp_missing"] = features.baseline_sbp.isna().astype(int)
    features["baseline_diabetes_and_htn"] = (
        features.baseline_diabetes * features.baseline_hypertension
    )
    features["egfr_min"] = observations.min(axis=1)
    features["egfr_max"] = observations.max(axis=1)
    features["egfr_mean"] = observations.mean(axis=1)
    features["egfr_max_drop_pct"] = np.maximum(
        0,
        100
        * (1 - observations.iloc[:, 1:].values / observations.iloc[:, :2].values).max(
            axis=1
        ),
    )
    features["g_transition_count"] = (
        np.diff(g_band(observations.values), axis=1) != 0
    ).sum(axis=1)
    features["egfr_below60_count"] = (observations < 60).sum(axis=1)
    return features
