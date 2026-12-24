"""Private software parity audit against existing local Layer 1 artifacts.

Does not read labels, publish patient rows, retrain, or estimate accuracy.
Run after the ML owner has rebuilt Layer 1 and the trained artifacts exist.
"""
import argparse
from io import StringIO
import json
import hashlib
from pathlib import Path

import numpy as np
import pandas as pd

from agents.inference_adapter import BASELINE_COLUMNS, ResearchModel, ROOT
from agents.legacy_route.features import engineer


def audit(root):
    root = Path(root)
    model = ResearchModel(root)

    def read(name):
        return pd.read_csv(root / "data/layer1" / (name + ".csv"),
                           index_col="member_key", float_precision="round_trip")

    split = read("split").train
    baseline = read("baseline")
    history = read("history").loc[split.index]
    history.columns = history.columns.astype(int)
    X, fixed, weights = model._weights()
    slope = fixed[1] + (history.values - X @ fixed) @ weights[1]
    features = engineer(baseline, history, slope)
    features = pd.read_csv(StringIO(features.to_csv(float_format="%.10g")),
                           index_col="member_key", float_precision="round_trip")
    fill = features.loc[split].median()
    filled = features.fillna(fill)
    train_hash = hashlib.sha256(filled.loc[split].to_csv().encode()).hexdigest()
    if list(features) != model.features or not np.allclose(
            fill[model.features], [model.medians[k] for k in model.features],
            rtol=1e-9, atol=1e-11):
        raise ValueError("Frozen preprocessing does not match reconstructed features")
    count, maxdiff, maxriskdiff = 0, 0.0, 0.0
    for pid in split.index[~split]:
        b = {k: None if pd.isna(baseline.loc[pid, k]) else float(baseline.loc[pid, k])
             for k in BASELINE_COLUMNS}
        row, _ = model.prepare(b, [float(v) for v in history.loc[pid]])
        expected = {k: float(filled.loc[pid, k]) for k in model.features}
        arr, exp = np.array([row[k] for k in model.features]), np.array(list(expected.values()))
        if not np.allclose(arr, exp, rtol=1e-8, atol=1e-10):
            raise ValueError("Feature path mismatch")
        maxdiff = max(maxdiff, float(np.max(abs(arr - exp))))
        a = model.score_prepared_research(row)["research_risk_12m"]
        b = model.score_prepared_research(expected)["research_risk_12m"]
        maxriskdiff = max(maxriskdiff, abs(a - b))
        count += 1
    if count != 118 or maxriskdiff >= 1e-12:
        raise ValueError("Holdout scorer path mismatch")
    reported = model.report["train_files_sha256"]["train_X.csv"]
    return {**model.metadata(), "training_medians_match_reconstructed": True,
            "reconstructed_train_X_sha256": train_hash, "reported_train_X_sha256": reported,
            "reconstructed_train_X_bytes_match": train_hash == reported,
            "internal_holdout_adapter_parity_rows": count,
            "max_feature_absolute_difference": maxdiff,
            "max_probability_absolute_difference": maxriskdiff,
            "note": "Software parity, not clinical performance. No holdout labels read."}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, default=ROOT)
    p.add_argument("--output", required=True, type=Path)
    args = p.parse_args()
    report = audit(args.root)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
