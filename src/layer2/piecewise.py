"""Medication phases for mock visits only. No imputation of real drug dates."""

import numpy as np
import pandas as pd
import statsmodels.api as sm


def fit_demo(tables, out):
    labs = pd.DataFrame(tables["labs"]).merge(
        pd.DataFrame(tables["pharmacy"])[["member_key", "assumed_start_month"]]
    )
    labs = labs[labs.groupby("member_key").month.transform("max") >= 10]
    t = labs.month.to_numpy() - labs.assumed_start_month.to_numpy()
    X = np.column_stack(
        [np.ones(len(t)), np.minimum(t, 0), np.clip(t, 0, 1), np.maximum(t - 1, 0)]
    )
    fit = sm.MixedLM(
        labs.egfr_2021.to_numpy(), X, groups=labs.member_key.values, exog_re=X
    ).fit(method="powell")
    assert fit.converged
    rows = []
    for key in pd.DataFrame(tables["pharmacy"]).member_key:
        v = labs[labs.member_key == key].set_index("month").egfr_2021
        row = dict(member_key=key, synthetic=1, fit_status="insufficient_followup")
        if len(v):
            intercept, pre, dip, post = (
                fit.fe_params + fit.random_effects[key].to_numpy()
            )
            row.update(
                fit_status="estimated",
                pre_slope_month=pre,
                initial_change=dip,
                post_slope_month=post,
                recovery_observed=int(v.loc[12] > v.loc[7]),
                drop_gt20pct=int((v.pct_change() < -0.2).any()),
            )
        rows.append(row)
    pd.DataFrame(rows).to_csv(out / "piecewise_demo.csv", index=False)
