"""Offline research inference using the existing ROUTE pipeline artifacts.

This is not a canonical-record converter or a clinical eligibility function.
No fitting, outcome reading, or automatic dispatch from Detection occurs here.
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
from pathlib import Path

from agents.legacy_route.layer3.predict import risk

ROOT = Path(__file__).resolve().parents[1]
BASELINE_COLUMNS = (
    "age", "gender", "SBP", "BMI", "Hb", "Alb", "Cr", "UPCR",
    "hypertension", "diabetes", "prevalence of CVD", "use of RAASi",
    "use of CCB", "use of diuretics", "urinary occult blood",
)
BINARY_COLUMNS = BASELINE_COLUMNS[8:14]
# Only the source manifest's observed training missingness is supported.
OPTIONAL_COLUMNS = {"SBP", "BMI", "Hb", "Alb", "UPCR", "urinary occult blood"}


def _finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def _read(path):
    def reject(token):
        raise ValueError("Non-finite JSON value: " + token)
    return json.loads(path.read_text(), parse_constant=reject)


def _validate_tree(tree, count):
    if not isinstance(tree, list) or not tree:
        raise ValueError("Empty tree")
    seen, stack = set(), [0]
    while stack:
        i = stack.pop()
        if type(i) is not int or not 0 <= i < len(tree) or i in seen:
            raise ValueError("Invalid forest topology")
        seen.add(i)
        node = tree[i]
        if not isinstance(node, list):
            raise ValueError("Invalid forest node")
        if len(node) == 1 and _finite(node[0]) and 0 <= node[0] <= 1:
            continue
        if (len(node) != 4 or type(node[0]) is not int
                or not 0 <= node[0] < count or not _finite(node[1])):
            raise ValueError("Invalid forest split")
        stack.extend(node[2:])
    if len(seen) != len(tree):
        raise ValueError("Unreachable tree nodes")


class ResearchModel:
    def __init__(self, root=ROOT):
        root = Path(root)
        paths = {"forest": root / "models/forest.json",
                 "report": root / "models/report.json",
                 "lmm": root / "data/layer2/lmm.json",
                 "manifest": root / "docs/fields.csv"}
        self.hashes = {k: hashlib.sha256(p.read_bytes()).hexdigest()
                       for k, p in paths.items()}
        self.forest = _read(paths["forest"])
        self.report = _read(paths["report"])
        self.lmm = _read(paths["lmm"])
        with paths["manifest"].open(newline="") as fh:
            self.manifest = list(csv.DictReader(fh))
        self.features = [r["feature"] for r in self.manifest]
        if (len(self.features) != 37 or len(set(self.features)) != 37
                or self.features != self.forest["features"]
                or self.forest["horizon_months"] != 12
                or len(self.forest["trees"]) != 400
                or self.report["features"] != 37
                or self.report["train_rows"] != 629
                or self.report["events"] != 67
                or self.report["holdout_ids"] != 118
                or self.report["parameters"]["n_estimators"] != 400):
            raise ValueError("Artifacts do not match the ROUTE research configuration")
        for tree in self.forest["trees"]:
            _validate_tree(tree, len(self.features))
        self.medians = self.lmm["training_medians"]
        if set(self.medians) != set(self.features) or not all(_finite(x) for x in self.medians.values()):
            raise ValueError("Invalid fitted feature medians")
        self.allowed_fill = {row["feature"] for row in self.manifest
                             if int(row["train_missing"]) > 0}
        for row in self.manifest:
            if row["feature"] in self.allowed_fill and (
                    not row["fill_if_missing"] or
                    not math.isclose(float(row["fill_if_missing"]), self.medians[row["feature"]],
                                     rel_tol=1e-8, abs_tol=1e-10)):
                raise ValueError("Manifest median mismatch")
        self._weights()

    def _weights(self):
        import numpy as np
        fixed = np.asarray(self.lmm["fixed"], dtype=float)
        cov = np.asarray(self.lmm["random_covariance"], dtype=float)
        variance = self.lmm["residual_variance"]
        if (fixed.shape != (2,) or cov.shape != (2, 2)
                or not np.isfinite(fixed).all() or not np.isfinite(cov).all()
                or not np.allclose(cov, cov.T) or np.linalg.eigvalsh(cov).min() <= 0
                or not _finite(variance) or variance <= 0):
            raise ValueError("Invalid fitted LMM parameters")
        X = np.column_stack((np.ones(3), [0.0, 0.5, 1.0]))
        weights = np.linalg.solve(X @ cov @ X.T + variance * np.eye(3), X @ cov).T
        return X, fixed, weights

    def metadata(self):
        return {"artifact_status": "structurally_verified", "feature_count": 37,
                "tree_count": 400, "horizon_months": 12,
                "training_patient_count": self.report["train_rows"],
                "training_event_count": self.report["events"],
                "hashes": dict(self.hashes), "clinical_approval": False}

    def prepare(self, baseline, egfr_history):
        """Caller supplies normalized ROUTE-format baseline, not raw EHR.

        Explicit null is supported only in the known training missingness fields.
        No eGFR point or undocumented boolean is imputed. Baseline units and
        coding must be reconciled by the model/data owner outside this method.
        """
        import numpy as np
        import pandas as pd
        from agents.legacy_route.features import engineer
        if set(baseline) != set(BASELINE_COLUMNS):
            raise ValueError("Expected exact ROUTE baseline columns")
        for k, v in baseline.items():
            if v is None and k in OPTIONAL_COLUMNS:
                continue
            if not _finite(v):
                raise ValueError("Missing or invalid baseline field: " + k)
        if any(baseline[k] not in (0, 1) for k in BINARY_COLUMNS):
            raise ValueError("Binary fields must be explicitly known 0/1")
        if baseline["gender"] not in (1, 2) or baseline["age"] < 18 or baseline["Cr"] <= 0:
            raise ValueError("Unsupported baseline demographics/creatinine")
        if baseline["UPCR"] is not None and baseline["UPCR"] < 0:
            raise ValueError("Invalid UPCR")
        if (not isinstance(egfr_history, (list, tuple)) or len(egfr_history) != 3
                or any(not _finite(x) or x <= 0 for x in egfr_history)):
            raise ValueError("Require exact finite positive eGFR measurements at months 0, 6, 12")
        b = pd.DataFrame([{k: np.nan if v is None else v for k, v in baseline.items()}],
                         index=["research"])
        obs = pd.DataFrame([egfr_history], columns=[0, 6, 12], index=b.index)
        X, fixed, weights = self._weights()
        slope = fixed[1] + (obs.values - X @ fixed) @ weights[1]
        frame = engineer(b, obs, slope)
        if list(frame.columns) != self.features:
            raise ValueError("Feature engineer/forest manifest mismatch")
        row, filled = {}, []
        for name, value in frame.iloc[0].items():
            if pd.isna(value):
                if name not in self.allowed_fill:
                    raise ValueError("Unsupported missing derived feature: " + name)
                row[name] = self.medians[name]
                filled.append(name)
            elif not math.isfinite(float(value)):
                raise ValueError("Nonfinite feature: " + name)
            else:
                # Match existing main.py: candidates.csv uses %.10g before fill.
                row[name] = float(format(float(value), ".10g"))
        return row, filled

    def score_prepared_research(self, features):
        """Existing portable scorer, only for a separately prepared research row."""
        if set(features) != set(self.features) or not all(_finite(v) for v in features.values()):
            raise ValueError("Expected exactly 37 finite numerical features")
        result = risk(features, self.forest)
        if not _finite(result) or not 0 <= result <= 1:
            raise ValueError("Invalid model probability")
        return {"research_only": True, "research_risk_12m": result,
                "prediction_dispatch_allowed": False, "model_sha256": self.hashes["forest"]}
