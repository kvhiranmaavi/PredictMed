"""Training-only REML fitting and closed-form conditional random effects."""

import warnings

import numpy as np
from statsmodels.regression.mixed_linear_model import MixedLM


def fit_mixed(y, x, z, groups):
    errors = []
    for method in ["lbfgs", "bfgs", "powell"]:
        try:
            with warnings.catch_warnings(record=True) as w:
                warnings.simplefilter("always")
                res = MixedLM(np.asarray(y), x, groups=groups, exog_re=z).fit(
                    reml=True, method=method, disp=False, maxiter=400
                )
            cov = np.asarray(res.cov_re)
            if (
                res.converged
                and np.isfinite(res.fe_params).all()
                and res.scale > 0
                and np.linalg.eigvalsh(cov).min() > 1e-9
            ):
                return dict(
                    beta=np.asarray(res.fe_params),
                    D=cov,
                    var=float(res.scale),
                    method=method,
                    converged=True,
                    warnings=[str(q.message) for q in w],
                    attempts=errors,
                )
            errors.append(method + ": unstable fit")
        except (ValueError, np.linalg.LinAlgError, ZeroDivisionError) as exc:
            errors.append(str(exc))
    raise ValueError("No reliable REML fit " + str(errors))


def fit_lmm(history):
    y = history.egfr.to_numpy()
    x = np.c_[np.ones(len(y)), history.years]
    return fit_mixed(y, x, x, history.member_key.to_numpy())


def conditional(m, x, z, y):
    cov = np.linalg.inv(np.linalg.inv(m["D"]) + z.T @ z / m["var"])
    delta = cov @ z.T @ (y - x @ m["beta"]) / m["var"]
    residual = y - x @ m["beta"] - z @ delta
    return delta, cov, residual


def trajectory(m, years, egfr):
    t = np.asarray(years, float)
    y = np.asarray(egfr, float)
    if (
        len(t) != len(y)
        or not np.isfinite(t).all()
        or not np.isfinite(y).all()
        or (y <= 0).any()
        or (np.diff(t) <= 0).any()
    ):
        raise ValueError("Invalid trajectory")
    if len(t) < 2:
        return dict(status="insufficient_history", n=len(t))
    t = t - t[0]
    x = np.c_[np.ones(len(y)), t]
    d, c, r = conditional(m, x, x, y)
    intercept, slope = m["beta"] + d
    si, ss = np.sqrt(np.diag(c))
    # Conditional residual covariance under fixed fitted parameters.
    rz = r / np.sqrt(np.maximum(1e-10, m["var"] - np.diag(x @ c @ x.T)))
    return dict(
        status="preliminary" if len(t) == 2 else "estimated",
        n=len(t),
        short_span=bool(t[-1] < 0.25),
        span_years=t[-1],
        intercept=intercept,
        intercept_sd=si,
        random_intercept=d[0],
        random_slope=d[1],
        lmm_slope_year=slope,
        slope_sd=ss,
        slope_low=slope - 1.96 * ss,
        slope_high=slope + 1.96 * ss,
        residual_rmse=np.sqrt(np.mean(r**2)),
        max_abs_z=np.max(abs(rz)),
        residual_review=bool(np.max(abs(rz)) > 3),
    )
