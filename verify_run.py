"""Post-run structural checks, independent of the winning model."""

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from src.layer1.cohort import digest, require


def check(out):
    p = Path(out) / "models"
    rd = lambda file: pd.read_csv(p / (file + ".csv"))
    load = lambda file: json.loads((p / (file + ".json")).read_text())
    report = load("training_report")
    oof = rd("outer_predictions")
    x = rd("candidate_features")
    s = rd("search")
    folds = rd("folds")
    cs = load("search_space")
    keys = set(x.member_key)
    require(
        x.shape == (report["n"], 50)
        and len(keys) == len(x)
        and x.member_key.str.startswith("R").all(),
        "Clinical candidate matrix",
    )
    require(
        oof.member_key.is_unique
        and set(oof.member_key) == keys
        and oof.risk_12m.between(0, 1).all(),
        "Out-of-fold coverage",
    )
    require(oof.outer_fold.nunique() == report["outer"], "Outer split count")
    require(
        (oof.ipcw == 0).sum() == report["early_censored"], "Early censoring weights"
    )
    for tag in [str(i) for i in range(report["outer"])] + ["refit"]:
        part = folds[folds.outer == tag]
        outer = (
            set() if tag == "refit" else set(oof[oof.outer_fold == int(tag)].member_key)
        )
        require(
            part.member_key.is_unique and set(part.member_key) == keys - outer,
            "Training split overlap",
        )
        require(
            part.inner_validation_fold.nunique() == report["inner"], "Inner split count"
        )
        scores = s[s.outer == tag].pivot(
            index="inner", columns="candidate", values="selection_loss"
        )
        require(
            scores.shape == (report["inner"], len(cs))
            and np.isfinite(scores.values).all(),
            "Incomplete search",
        )
        winner = int(scores.mean().idxmin())
        if tag == "refit":
            require(winner == report["winner"], "Refit mismatch")
        else:
            require(
                oof.loc[oof.outer_fold.eq(int(tag)), "candidate"].eq(winner).all(),
                "Winner mismatch",
            )
    for name, sha in load("model_metadata")["hashes"].items():
        require(digest(p / name) == sha, "Model changed")
    require(report["reload_error"] < 1e-10, "Serialization mismatch")
    fields = load("selected_features")
    require(
        len(fields) == report["selected_features"]
        and np.isfinite(x[fields].values).all(),
        "Nonfinite inputs",
    )
    print(
        "PASS. Verified",
        len(keys),
        "unique clinical OOF rows,",
        len(s),
        "inner fits, feature schema, weights, selection and artifact hashes.",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("run")
    check(parser.parse_args().run)
