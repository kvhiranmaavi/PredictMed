import pandas as pd
import numpy as np


def simulate(X):
    rng = np.random.default_rng(20261218)
    rows = []
    summaries = []
    for key, x in X.iterrows():
        # Vary visit spacing while keeping the three observed anchor dates.
        t = np.array([0, rng.uniform(1, 3), 5, 6, 7, rng.uniform(8, 10), 12])
        anchor = np.interp(t, [0, 6, 12], x[["egfr_m0", "egfr_m6", "egfr_m12"]].values)
        dm = x.baseline_diabetes
        sbp = x.baseline_sbp if pd.notna(x.baseline_sbp) else 130
        bp = np.clip(
            sbp + rng.normal(0, 8, len(t)) + rng.normal(0, 4) * t / 12, 85, 225
        )
        dbp = np.clip(75 + 0.25 * (bp - 125) + rng.normal(0, 5, len(t)), 45, 110)
        hba = np.clip(
            rng.normal(7.4 if dm else 5.4, 0.45)
            + rng.normal(0, 0.22, len(t))
            + rng.normal(0, 0.36) * t / 12,
            4,
            13,
        )
        u = np.exp(
            rng.uniform(np.log(5), np.log(800))
            + rng.normal(0, 0.2, len(t))
            + rng.normal(0, 0.45) * t / 12
        )
        med = rng.random() < 0.55
        # All medication details are fictional. No clinical threshold or prescription rule is implied.
        fills = [6] if med else []
        if med and rng.random() < 0.8:
            fills.append(9)
        admission = int(rng.poisson(0.35))
        aki = int(admission > 0 and rng.random() < 0.28)
        for j, m in enumerate(t):
            rows.append(
                [
                    key,
                    round(m, 4),
                    int(j in [0, 3, 6]),
                    anchor[j],
                    u[j],
                    bp[j],
                    dbp[j],
                    hba[j],
                    int(m in fills),
                ]
            )
        slope = lambda a: np.polyfit(t / 12, a, 1)[0]
        summaries.append(
            [
                key,
                u[-1],
                np.log1p(u[-1]),
                slope(np.log1p(u)),
                u[-1] / u[0],
                bp.mean(),
                bp.max(),
                bp.std(ddof=1),
                slope(bp),
                dbp.mean(),
                hba[-1],
                slope(hba),
                med,
                len(fills),
                len(fills) > 1,
                admission,
                aki,
            ]
        )
    visits = pd.DataFrame(
        rows,
        columns=[
            "member_key",
            "scenario_month",
            "observed_egfr_anchor",
            "egfr_observed_or_interpolated",
            "sim_uacr",
            "sim_sbp",
            "sim_dbp",
            "sim_hba1c",
            "sim_mock_fill",
        ],
    )
    feats = (
        pd.DataFrame(summaries, columns=["member_key"] + list(defs))
        .set_index("member_key")
        .astype(float)
    )
    return visits, feats


defs = {
    "sim_uacr_last": "UACR mg/g at month 12",
    "sim_log_uacr_last": "log(1 + last UACR)",
    "sim_log_uacr_slope": "Annual slope of log(1 + UACR)",
    "sim_uacr_ratio": "Month 12 / month 0 UACR",
    "sim_sbp_mean": "Mean systolic BP",
    "sim_sbp_max": "Maximum systolic BP",
    "sim_sbp_sd": "Sample SD of systolic BP",
    "sim_sbp_slope": "Annual systolic BP slope",
    "sim_dbp_mean": "Mean diastolic BP",
    "sim_hba1c_last": "Month 12 HbA1c percent",
    "sim_hba1c_slope": "Annual HbA1c slope",
    "sim_mock_med_start": "Fictional drug start at month 6",
    "sim_mock_fills": "Count of fictional fills",
    "sim_mock_refill": "Second fill recorded",
    "sim_admissions": "Mock hospitalization count over history",
    "sim_prior_aki": "Mock history of acute kidney injury",
}


def build(train, demo):
    demo.mkdir(exist_ok=True, parents=True)
    v, f = simulate(train)
    assert f.index.equals(train.index) and v.scenario_month.between(0, 12).all()
    assert v.groupby("member_key").size().eq(7).all()
    for m in (0, 6, 12):
        assert np.allclose(
            v[v.scenario_month == m].egfr_observed_or_interpolated,
            train["egfr_m" + str(m)],
        )
    v.to_csv(demo / "scenario_visits.csv", index=False)
    pair = train.join(f, validate="one_to_one")
    assert pair.shape == (629, 53) and pair[train.columns].equals(train)
    pair.to_csv(demo / "paired_53.csv")
    pd.Series(defs, name="simulated_field_meaning").rename_axis("feature").to_csv(
        demo / "simulated_fields.csv"
    )
