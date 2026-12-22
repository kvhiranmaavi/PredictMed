"""Train the 400-tree forest and verify the portable 12-month export."""

from pathlib import Path
import json, sys, hashlib

import pandas as pd
import numpy as np
from sksurv.ensemble import RandomSurvivalForest
from sksurv.util import Surv
from .predict import risk


def fit(src, out):
    out.mkdir(parents=True, exist_ok=True)
    X = pd.read_csv(src / "train_X.csv", index_col="member_key")
    y = pd.read_csv(src / "train_y.csv", index_col="member_key")
    test = pd.read_csv(src / "test_X.csv", usecols=["member_key"])
    assert X.index.equals(y.index) and X.index.is_unique and test.member_key.is_unique
    assert len(test) == 118 and not set(X.index) & set(test.member_key)
    assert X.shape == (629, 37) and np.isfinite(X.values).all()
    assert not set(X) & set(y) and not any(k.startswith("sim_") for k in X)
    assert y.event.isin([0, 1]).all() and y.months_observed.between(1, 12).all()
    assert y.status.eq("progression").equals(y.event.eq(1))
    params = dict(
        n_estimators=400,
        min_samples_leaf=12,
        min_samples_split=24,
        max_features="sqrt",
        n_jobs=2,
        random_state=42,
    )
    forest = RandomSurvivalForest(**params).fit(
        X, Surv.from_arrays(y.event.astype(bool), y.months_observed)
    )
    assert forest.unique_times_[-1] == 12
    data = dict(features=list(X), trees=[], horizon_months=12)
    for estimator in forest.estimators_:
        t = estimator.tree_
        data["trees"].append(
            [
                (
                    [1 - float(t.value[i, -1, 1])]
                    if t.children_left[i] < 0
                    else [
                        int(t.feature[i]),
                        float(t.threshold[i]),
                        int(t.children_left[i]),
                        int(t.children_right[i]),
                    ]
                )
                for i in range(t.node_count)
            ]
        )
    file = out / "forest.json"
    file.write_text(json.dumps(data, separators=(",", ":"), allow_nan=False))
    loaded = json.loads(file.read_text())
    pred = np.array([risk(r, loaded) for r in X.to_dict("records")])
    native = 1 - forest.predict_survival_function(X, return_array=True)[:, -1]
    assert ((0 <= pred) & (pred <= 1)).all() and np.allclose(
        native, pred, atol=1e-12, rtol=0
    )
    report = dict(
        parameters=params,
        train_rows=len(X),
        events=int(y.event.sum()),
        holdout_ids=len(test),
        features=len(X.columns),
        max_export_error=float(abs(pred - native).max()),
        train_files_sha256={
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in [src / "train_X.csv", src / "train_y.csv"]
        },
    )
    (out / "report.json").write_text(json.dumps(report, indent=2))
    return report
