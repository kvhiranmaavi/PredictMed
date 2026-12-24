"""Nested patient-level model selection. No outer-fold outcomes enter selection."""

import importlib.metadata as meta
import json
import sys

import joblib
import numpy as np
import pandas as pd
from sklearn.model_selection import ParameterSampler, StratifiedKFold
from sksurv.ensemble import RandomSurvivalForest
from sksurv.util import Surv

from ..layer1.cohort import digest, require
from ..layer2.features import fit_features, transform

SEED = 42
GRID = dict(
    n_estimators=[200, 400, 600],
    min_samples_leaf=[5, 10, 15, 20],
    min_samples_split=[10, 20, 30],
    max_features=["sqrt", "log2", 0.5],
    max_depth=[None, 5, 10, 15],
)


def dump(p, x):
    def conv(v):
        if isinstance(v, np.ndarray):
            return v.tolist()
        if isinstance(v, np.generic):
            return v.item()
        raise TypeError(str(type(v)))

    p.write_text(json.dumps(x, default=conv, allow_nan=False, indent=2))


def predict(model, x):
    idx = np.searchsorted(model.unique_times_, 12, side="right") - 1
    require(idx >= 0, "Insufficient follow-up")
    return np.clip(
        1 - model.predict_survival_function(x, return_array=True)[:, idx], 0, 1
    )


def weights(train, test):
    # G(t-) excludes administrative censoring at month 12. Tied events occur first.
    w = np.ones(len(test))
    for t in sorted(train.time_months.unique()):
        if t >= 12:
            break
        tied = train.time_months == t
        failures = (tied & train.event.eq(1)).sum()
        censored = tied.sum() - failures
        if censored:
            g = 1 - censored / ((train.time_months >= t).sum() - failures)
            require(g > 0, "Censoring support exhausted")
            w[test.time_months.to_numpy() > t] /= g
    w[(test.event.eq(0) & (test.time_months < 12)).to_numpy()] = 0
    return w


def loss(y, p, w):
    return float(np.mean(w * (y.event.to_numpy() - p) ** 2))


def subset(h, idx):
    return h[h.member_key.isin(idx)]


def fit(x, y, params, jobs):
    require(
        x.index.equals(y.index) and np.isfinite(x.values).all(), "Invalid fit alignment"
    )
    return RandomSurvivalForest(random_state=SEED, n_jobs=jobs, **params).fit(
        x, Surv.from_arrays(y.event.astype(bool), y.time_months)
    )


def folds(y, n, seed):
    for a, b in StratifiedKFold(n_splits=n, shuffle=True, random_state=seed).split(
        y, y.event
    ):
        train = y.index[a]
        val = y.index[b]
        require(train.intersection(val).empty, "Member overlap")
        yield train, val


def candidates(smoke, draws):
    params = list(ParameterSampler(GRID, n_iter=draws, random_state=SEED))
    base = dict(
        n_estimators=400,
        min_samples_leaf=12,
        min_samples_split=24,
        max_features="sqrt",
        max_depth=None,
    )
    if smoke:
        params = params[:1]
        base["n_estimators"] = 6
    c = [(mode, base) for mode in ["core37", "expanded", "compact", "without_lmm"]]
    for i, p in enumerate(params):
        if smoke:
            p["n_estimators"] = 8
        c.append((["expanded", "compact", "core37", "without_lmm"][i % 4], p))
    return c


def save_partition(root, tag, prep, train_ids, valid_ids, results):
    """New runs only. Missing medians remain explicitly unavailable."""
    path = root / "partitions" / tag
    path.mkdir(parents=True, exist_ok=False)
    dump(path / "state.json", dict(
        schema_version=prep["schema_version"], train=list(train_ids), validation=list(valid_ids),
        lmm=prep["lmm"], medians={k: None if pd.isna(v) else float(v)
                                 for k,v in prep["medians"].items()},
        selected=prep["modes"], exclusions=prep["dropped"], missing=prep["missing"],
        seeds=dict(outer=SEED+1, inner=SEED, sampler=SEED, forest=SEED)))
    pd.concat(results).to_csv(path / "validation.csv")


def select(b, h, y, cs, n, jobs, tag, trace, splits, out):
    scores = []
    for k, (a, v) in enumerate(folds(y, n, SEED)):
        print(f"{tag} inner {k + 1}/{n}", flush=True)
        splits.extend((tag, k, key) for key in v)
        prep, x, _, _ = fit_features(b.loc[a], subset(h, a))
        valid, _ = transform(b.loc[v], subset(h, v), prep)
        w = weights(y.loc[a], y.loc[v])
        results = []
        row = []
        for i, (mode, p) in enumerate(cs):
            fields = prep["modes"][mode]
            model = fit(x[fields], y.loc[a], p, jobs)
            prediction = predict(model, valid[fields])
            value = loss(y.loc[v], prediction, w)
            results.append(pd.DataFrame(dict(candidate=i, mode=mode, risk=prediction,
                                             ipcw=w, loss=value), index=v))
            row.append(value)
            trace.append([tag, k, i, mode, len(fields), value])
        save_partition(out, f"{tag}/inner_{k}", prep, a, v, results)
        scores.append(row)
    return int(np.argmin(np.mean(scores, axis=0)))


def train(b, h, y, out, manifest, smoke=False, draws=8, jobs=1):
    out.mkdir(exist_ok=True, parents=True)
    outer, inner = (2, 2) if smoke else (5, 3)
    cs = candidates(smoke, draws)
    trace = []
    splits = []
    preds = []
    importance = []
    dump(out / "search_space.json", cs)
    for i, (a, v) in enumerate(folds(y, outer, SEED + 1)):
        bt = b.loc[a]
        ht = subset(h, a)
        yt = y.loc[a]
        winner = select(bt, ht, yt, cs, inner, jobs, str(i), trace, splits, out)
        prep, x, _, _ = fit_features(bt, ht)
        xt, _ = transform(b.loc[v], subset(h, v), prep)
        mode, p = cs[winner]
        fields = prep["modes"][mode]
        model = fit(x[fields], yt, p, jobs)
        risk = predict(model, xt[fields])
        w = weights(yt, y.loc[v])
        preds.append(
            pd.DataFrame(
                dict(outer_fold=i, candidate=winner, risk_12m=risk, ipcw=w), index=v
            )
        )
        save_partition(out, f"{i}/outer", prep, a, v, [preds[-1]])
        # Diagnostics only. Never fed back into the search.
        if not smoke:
            rng = np.random.default_rng(SEED + i)
            original = loss(y.loc[v], risk, w)
            for name in fields:
                u = xt[fields].copy()
                u[name] = rng.permutation(u[name].values)
                importance.append(
                    (i, name, loss(y.loc[v], predict(model, u), w) - original)
                )
        pd.concat(preds).to_csv(out / "outer_predictions.csv")
    require(
        pd.concat(preds).index.is_unique
        and set(pd.concat(preds).index) == set(b.index),
        "OOF coverage",
    )
    winner = select(b, h, y, cs, inner, jobs, "refit", trace, splits, out)
    mode, p = cs[winner]
    prep, x, diag, corr = fit_features(b, h)
    fields = prep["modes"][mode]
    model = fit(x[fields], y, p, jobs)
    pd.DataFrame(
        trace,
        columns=["outer", "inner", "candidate", "mode", "n_features", "selection_loss"],
    ).to_csv(out / "search.csv", index=False)
    pd.DataFrame(
        splits, columns=["outer", "inner_validation_fold", "member_key"]
    ).to_csv(out / "folds.csv", index=False)
    pd.DataFrame(importance, columns=["outer_fold", "feature", "delta_brier"]).to_csv(
        out / "permutation_diagnostics.csv", index=False
    )
    x.to_csv(out / "candidate_features.csv")
    diag.to_csv(out / "individual_trends.csv")
    corr.to_csv(out / "spearman_abs.csv")
    dump(out / "selected_features.json", fields)
    dump(out / "hyperparameters.json", p)
    dump(
        out / "feature_schema.json",
        dict(
            version=prep["schema_version"], missing=prep["missing"], candidates=list(x), removed=prep["dropped"], schedule=[0, 6, 12], horizon=12
        ),
    )
    dump(out / "lmm.json", prep["lmm"])
    for name, obj in [
        ("rsf_model", model),
        ("preprocessing", prep),
        ("lmm_model", prep["lmm"]),
    ]:
        joblib.dump(obj, out / (name + ".joblib"), compress=3)
    prep2 = joblib.load(out / "preprocessing.joblib")
    model2 = joblib.load(out / "rsf_model.joblib")
    x2, _ = transform(b, h, prep2)
    error = float(np.max(abs(predict(model2, x2[fields]) - predict(model, x[fields]))))
    require(error < 1e-10, "Reload mismatch")
    dump(
        out / "training_report.json",
        dict(
            profile="smoke_only" if smoke else "nested",
            n=len(y),
            events=int(y.event.sum()),
            early_censored=int((y.status == "early_censored").sum()),
            outer=outer,
            inner=inner,
            seed=SEED,
            selected_mode=mode,
            selected_features=len(fields),
            winner=winner,
            trees=len(model.estimators_),
            reload_error=error,
            selection="minimum mean inner IPCW Brier at 12 months",
            final_fit="all eligible real records after cross-fitting",
            synthetic_rows=0,
        ),
    )
    dump(
        out / "model_metadata.json",
        dict(
            manifest=manifest,
            python=sys.version,
            packages={
                k: meta.version(k)
                for k in [
                    "pandas",
                    "numpy",
                    "scipy",
                    "scikit-learn",
                    "scikit-survival",
                    "statsmodels",
                    "joblib",
                    "pandera",
                ]
            },
            hashes={f.name: digest(f) for f in out.glob("*.joblib")},
        ),
    )
    dump(out / "run_hashes.json", {f.relative_to(out).as_posix(): digest(f)
                                    for f in out.rglob("*") if f.is_file()})
    print("Saved and reloaded", out, flush=True)
