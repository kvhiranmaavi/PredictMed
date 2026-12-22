"""Run a single stage or rebuild the project from its input workbook."""

import argparse
import json
import os
from pathlib import Path

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
import pandas as pd
from src.layer1.harmonize import read_workbook, calculate_ckd_epi, member_keys
from src.layer1.classify import classify
from src.targets import landmark
from src.features import engineer

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
INPUT = DATA / "input" / "PredictMed_ROUTE.xlsx"
L1 = DATA / "layer1"
L2 = DATA / "layer2"
MATRIX = DATA / "model_37"


def layer1():
    baseline, history, outcomes = read_workbook(INPUT)
    epi = calculate_ckd_epi(baseline)
    keys = member_keys(baseline)
    timeline = classify(history)
    reason, labels = landmark(outcomes, history)
    L1.mkdir(parents=True, exist_ok=True)

    def save(df, name):
        df.rename(index=keys.to_dict()).rename_axis("member_key").to_csv(
            L1 / (name + ".csv")
        )

    save(baseline, "baseline")
    save(history, "history")
    save(timeline.set_index("ID"), "timeline")
    save(
        pd.DataFrame(
            {
                "eligibility": reason,
                "egfr_original": baseline.eGFR,
                "egfr_2021": epi,
                "difference": epi - baseline.eGFR,
            }
        ),
        "eligibility",
    )
    save(labels, "labels")
    # Preserve the V3 member split without retaining raw identifiers in output tables.
    import hashlib

    split = pd.DataFrame(
        {
            "train": [
                int(hashlib.sha256(("split-" + i).encode()).hexdigest()[:8], 16) % 5
                != 0
                for i in labels.index
            ]
        },
        index=labels.index,
    )
    save(split, "split")
    print(
        "Layer 1 complete.",
        len(baseline),
        "members,",
        len(labels),
        "eligible. See data/layer1/timeline.csv",
    )


def read(folder, name):
    file = folder / (name + ".csv")
    if not file.exists():
        raise SystemExit(
            f"Missing {file.name}. Run python main.py all to rebuild the stages in order."
        )
    return pd.read_csv(file, index_col="member_key", float_precision="round_trip")


def layer2():
    from src.layer2.lmm import estimate

    train = read(L1, "split").train
    history = read(L1, "history").loc[train.index]
    history.columns = history.columns.astype(int)
    slope, parameters = estimate(history, train)
    features = engineer(read(L1, "baseline"), history, slope)
    expected = pd.read_csv(ROOT / "docs" / "fields.csv").feature.tolist()
    assert list(features) == expected
    L2.mkdir(parents=True, exist_ok=True)
    features.to_csv(L2 / "candidates.csv", float_format="%.10g")
    features = read(L2, "candidates")
    labels = read(L1, "labels")
    fill = features.loc[train].median()
    MATRIX.mkdir(parents=True, exist_ok=True)
    for name, mask in [("train", train), ("test", ~train)]:
        features.loc[mask].fillna(fill).to_csv(MATRIX / (name + "_X.csv"))
        labels.loc[mask].to_csv(MATRIX / (name + "_y.csv"))
    parameters["training_medians"] = fill.to_dict()
    (L2 / "lmm.json").write_text(json.dumps(parameters, indent=2))
    print(
        "Layer 2 complete.",
        features.shape[1],
        "predictors.",
        train.sum(),
        "training and",
        (~train).sum(),
        "test patients. See data/model_37/",
    )


def train():
    from src.layer3.train_rsf import fit

    r = fit(MATRIX, ROOT / "models")
    print(
        "Layer 3 complete.",
        r["parameters"]["n_estimators"],
        "trees.",
        r["events"],
        "training events. See models/forest.json",
    )


def demo():
    from src.simulation.members import generate
    from src.layer2.piecewise import fit_demo
    from src.simulation.hybrid import build

    out = DATA / "simulation"
    out.mkdir(exist_ok=True, parents=True)
    tables = generate(out)
    fit_demo(tables, out)
    build(
        read(L2, "candidates").loc[read(MATRIX, "train_X").index], DATA / "hybrid_demo"
    )
    print("Separate simulation complete. No synthetic fields entered training.")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O so data checks stay enabled.")
    stages = {"layer1": layer1, "layer2": layer2, "train": train, "demo": demo}
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=["all", *stages], nargs="?", default="all")
    stage = parser.parse_args().stage
    for run in (stages.values() if stage == "all" else [stages[stage]]):
        run()
