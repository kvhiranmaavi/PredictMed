"""Read-only evaluation of the frozen 12-month PredictMed forest."""

import hashlib
import json
import os
from io import StringIO
from pathlib import Path

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
import numpy as np
import pandas as pd
from scipy.optimize import brentq
from scipy.special import expit, logit
from sklearn.model_selection import StratifiedKFold
from sksurv.ensemble import RandomSurvivalForest
from sksurv.util import Surv

from src.features import engineer
from src.layer2.lmm import estimate
from src.layer3.predict import risk

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
MODELS = ROOT / "models"
H = 12
SEED = 42
REPS = 5000


def check(ok, message):
    if not ok:
        raise ValueError(message)


def read(name):
    df = pd.read_csv(DATA / (name + ".csv"), index_col="member_key",
                     float_precision="round_trip")
    check(df.index.is_unique and not df.index.hasnans, name + ": invalid member keys")
    return df


def targets(y):
    t = y.months_observed.to_numpy(float)
    e = y.event.to_numpy(bool)
    check(y.event.isin([0, 1]).all() and np.array_equal(e, y.status == "progression")
          and np.all((t > 0) & (t <= H)), "Invalid survival targets")
    return t, e


def weights(train_t, train_e, t):
    """Reverse KM G(t-). Events precede censoring within a recorded month."""
    g = np.ones(len(t))
    for u in np.unique(train_t[~train_e & (train_t < H)]):
        censored = np.sum((train_t == u) & ~train_e)
        g[t > u] *= 1 - censored / (np.sum(train_t > u) + censored)
    check(train_t.max() >= H and np.all(g > 0), "Insufficient censoring support")
    return 1 / g


def groups(p, case, control):
    """Descending score groups, so tied scores always enter together."""
    order = np.argsort(-p)
    starts = np.r_[0, np.flatnonzero(np.diff(p[order])) + 1]
    return (p[order][starts], np.add.reduceat(case[order], starts),
            np.add.reduceat(control[order], starts))


def choose_threshold(y, model, params):
    t, e = targets(y)
    history = read("layer1/history").loc[y.index]
    history.columns = history.columns.astype(int)
    check(list(history) == [0, 6, H], "Unexpected history months")
    baseline = read("layer1/baseline").loc[y.index]
    oof, w = np.full(len(y), np.nan), np.zeros(len(y))
    folds = StratifiedKFold(n_splits=5, shuffle=True, random_state=SEED)
    for k, (fit, valid) in enumerate(folds.split(history, e), 1):
        print(f"Training-only validation fold {k}/5", flush=True)
        mask = pd.Series(False, index=y.index)
        mask.iloc[fit] = True
        slope, _ = estimate(history, mask)
        x = engineer(baseline, history, slope)
        check(list(x) == model["features"], "Feature schema mismatch")
        # Reproduce Layer 2 candidate rounding without writing intermediate files.
        x = pd.read_csv(StringIO(x.to_csv(index=False, float_format="%.10g")),
                        float_precision="round_trip")
        x = x.fillna(x.iloc[fit].median())
        check(np.isfinite(x.values).all(), "Invalid fold features")
        forest = RandomSurvivalForest(**params).fit(
            x.iloc[fit], Surv.from_arrays(e[fit], t[fit]))
        check(forest.unique_times_[-1] == H, "Fold lacks 12-month follow-up")
        oof[valid] = 1 - forest.predict_survival_function(
            x.iloc[valid], return_array=True)[:, -1]
        w[valid] = weights(t[fit], e[fit], t[valid])
    check(np.isfinite(oof).all(), "Missing out-of-fold predictions")
    scores, a, b = groups(oof, w * e, w * (~e & (t == H)))
    j = np.cumsum(a) / a.sum() - np.cumsum(b) / b.sum()
    # Highest threshold wins ties. Exclude cutoffs supported only by unknowns.
    return scores[np.argmax(np.where(a + b > 0, j, -np.inf))]


def ratio(a, b):
    return a / b if b else np.nan


def calibration(p, a, b):
    # Marginal KM risk is reported separately. Fit weighted logistic calibration
    # with a fixed unit slope for the intercept, then estimate a free slope.
    keep = (a + b) > 0
    z = logit(np.clip(p[keep], 1e-6, 1 - 1e-6))
    w = (a + b)[keep]
    events = a.sum()
    if not events or not b.sum():
        return np.nan, np.nan

    def offset(s):
        return brentq(lambda c: w @ expit(c + s * z) - events,
                      -50 - abs(s) * 15, 50 + abs(s) * 15)

    intercept = offset(1)
    pos, neg = z[a[keep] > 0], z[b[keep] > 0]
    if pos.min() >= neg.max() or neg.min() >= pos.max():
        return intercept, np.nan
    try:
        slope = brentq(lambda s: z @ (a[keep] - w * expit(offset(s) + s * z)),
                       -100, 100)
    except (ValueError, RuntimeError):
        slope = np.nan
    return intercept, slope


def km(t, e):
    if not len(t) or t.max() < H:
        return np.nan
    return 1 - np.prod([1 - np.sum(e & (t == u)) / np.sum(t >= u)
                        for u in np.unique(t[e])])


def metrics(t, e, p, w, cut, bins):
    # Unknowns have zero binary weight but contribute to earlier risk sets.
    a, b = w * e, w * (~e & (t == H))
    high = p >= cut
    tp, fn = a[high].sum(), a[~high].sum()
    fp, tn = b[high].sum(), b[~high].sum()
    _, cases, controls = groups(p, a, b)
    hits, false = np.cumsum(cases), np.cumsum(controls)
    auc = ratio(controls @ (hits - cases / 2), a.sum() * b.sum())
    precision = np.divide(hits, hits + false, out=np.zeros_like(hits),
                          where=hits + false > 0)
    ap = ratio(cases @ precision, a.sum())

    # Uno-style concordance. Exclude tied events, include same-month
    # event/censor pairs under the event-first convention. Half credit for ties.
    u = t[e, None]
    pairs = ((u < t) | ((u == t) & ~e)) * w[e, None] ** 2
    diff = p[e, None] - p
    concordance = ratio((pairs * ((diff > 0) + 0.5 * (diff == 0))).sum(), pairs.sum())
    observed = km(t, e)
    intercept, slope = calibration(p, a, b)
    result = {
        "Accuracy (%)": 100 * ratio(tp + tn, tp + tn + fp + fn),
        "Precision": ratio(tp, tp + fp), "Recall / sensitivity": ratio(tp, tp + fn),
        "F1-score": ratio(2 * tp, 2 * tp + fp + fn),
        "Specificity": ratio(tn, tn + fp), "ROC-AUC": auc,
        "PR-AUC (average precision)": ap, "C-index (IPCW)": concordance,
        "Brier score": np.mean(a * (1 - p)**2 + b * p**2),
        "TN": tn, "FP": fp, "FN": fn, "TP": tp,
        "Mean predicted risk": p.mean(), "Observed risk (KM)": observed,
        "Observed / expected": ratio(observed, p.mean()),
        "Calibration intercept": intercept, "Calibration slope": slope,
    }
    for i in range(3):
        mask = bins == i
        result[f"Group {i+1} predicted"] = p[mask].mean() if mask.any() else np.nan
        result[f"Group {i+1} observed (KM)"] = km(t[mask], e[mask])
    return result


def report(t, e, p, w, cut):
    bins = np.searchsorted(np.quantile(p, [1/3, 2/3]), p, side="right")
    point = metrics(t, e, p, w, cut, bins)
    known = e | (t == H)
    print(f"Patients {len(t)}, events {e.sum()}, early censored {(~known).sum()}, "
          f"event-free at 12 months {(known & ~e).sum()}, max IPCW {w.max():.3f}")
    print("Confusion matrices: rows actual 0/1, columns predicted 0/1")
    print("Raw known outcomes only:")
    print(np.bincount(2 * e[known] + (p[known] >= cut), minlength=4).reshape(2, 2))
    print("IPCW weighted counts:")
    print(np.array([[point["TN"], point["FP"]], [point["FN"], point["TP"]]]).round(3))
    print("Risk groups low to high:", np.bincount(bins, minlength=3))
    print(f"Computing {REPS} patient bootstrap replicates (fixed model and cutoff)...",
          flush=True)
    rng = np.random.default_rng(SEED)
    samples = []
    for _ in range(REPS):
        idx = rng.integers(len(t), size=len(t))
        samples.append(metrics(t[idx], e[idx], p[idx], w[idx], cut, bins[idx]))
    boot = pd.DataFrame(samples)
    print(f"{'12-month metric':30} {'Estimate':>10}    95% percentile CI    Undefined draws")
    for key, value in point.items():
        valid = boot[key].dropna()
        lo, hi = valid.quantile([.025, .975]) if len(valid) else (np.nan, np.nan)
        print(f"{key:30} {value:10.4f}    [{lo:8.4f}, {hi:8.4f}]  {REPS-len(valid)}")
    print("Few events: estimates and calibration groups are exploratory. "
          "Intervals condition on training, censoring weights and fixed group boundaries.")
    print("Death treated as censoring. IPCW assumes independent censoring. "
          "Calibration logits clipped at 1e-6 and 1-1e-6. nan = not estimable.")


def main():
    if not __debug__:
        raise SystemExit("Run without -O to retain preprocessing checks.")
    model = json.loads((MODELS / "forest.json").read_text())
    meta = json.loads((MODELS / "report.json").read_text())
    check(model["horizon_months"] == H and len(model["trees"]) ==
          meta["parameters"]["n_estimators"] == 400 and len(model["features"]) == 37,
          "Unexpected forest configuration")
    for name in ("train_X.csv", "train_y.csv"):
        digest = hashlib.sha256((DATA / "model_37" / name).read_bytes()).hexdigest()
        check(digest == meta["train_files_sha256"][name], "Training file changed: " + name)
    train = read("model_37/train_y")
    check(len(train) == 629 and train.event.sum() == 67, "Unexpected training cohort")
    cut = choose_threshold(train, model, meta["parameters"])
    print(f"Frozen training-only Youden threshold: risk >= {cut!r}", flush=True)

    x, y = read("model_37/test_X"), read("model_37/test_y")
    check(x.shape == (118, 37) and list(x) == model["features"]
          and x.index.equals(y.index) and train.index.intersection(x.index).empty,
          "Holdout schema, alignment or separation error")
    t, e = targets(y)
    w = weights(*targets(train), t)
    p = np.array([risk(row, model) for row in x.to_dict("records")])
    check(np.all((p >= 0) & (p <= 1)), "Invalid exported probabilities")
    report(t, e, p, w, cut)


if __name__ == "__main__":
    main()
