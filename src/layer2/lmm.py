"""Train-only mixed model with a random intercept and a random annual slope."""

import statsmodels.api as sm
import pandas as pd
import numpy as np


def estimate(observations, train):
    eligible_ids = observations.index
    years = np.array([0.0, 0.5, 1.0])
    # Population fit only on training histories. Estimate held-out slopes using
    # each person's own three pre-index results and frozen training parameters.
    X = np.column_stack((np.ones(3), years))
    Z = np.tile(X, (int(train.sum()), 1))
    fit = sm.MixedLM(
        observations.loc[train].values.ravel(),
        Z,
        groups=np.repeat(eligible_ids[train], 3),
        exog_re=Z,
    ).fit(method=["lbfgs", "bfgs", "powell"], reml=True)
    assert fit.converged and np.linalg.eigvalsh(fit.cov_re).min() > 0
    covariance = fit.cov_re
    weights = np.linalg.solve(
        X @ covariance @ X.T + fit.scale * np.eye(3), X @ covariance
    ).T
    slope = fit.fe_params[1] + (observations.values - X @ fit.fe_params) @ weights[1]
    assert np.allclose(
        slope[train],
        [fit.fe_params[1] + fit.random_effects[i].iloc[1] for i in eligible_ids[train]],
    )
    return slope, dict(
        fixed=fit.fe_params.tolist(),
        random_covariance=covariance.tolist(),
        residual_variance=float(fit.scale),
        shared_conditional_slope_sd=float(
            np.sqrt((covariance - weights @ X @ covariance)[1, 1])
        ),
    )
