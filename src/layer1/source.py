"""Cross-check supplied retrospective CSVs against the supplied workbook, without modifying either."""

import numpy as np
import pandas as pd

from .cohort import BASE, require
from .rules import jsn


def reconcile(root, b, h, y):
    raw = pd.read_excel(root / "source/PredictMed_ROUTE.xlsx", sheet_name=None)
    lookup = (
        pd.read_csv(root / "source/linkage.csv")
        .set_index("source_id", verify_integrity=True)
        .member_key
    )
    require(lookup.is_unique, "Duplicate member mapping")

    def mapped(name):
        frame = raw[name].copy()
        frame["member_key"] = frame.ID.map(lookup)
        require(frame.member_key.notna().all(), "Unmapped workbook ID")
        return frame

    baseline = (
        mapped("Baseline").set_index("member_key", verify_integrity=True).sort_index()
    )
    wide = (
        mapped("Scheduled results")
        .pivot(index="member_key", columns="visit_month", values="eGFR")
        .sort_index()
    )
    outcomes = (
        mapped("Outcomes").set_index("member_key", verify_integrity=True).sort_index()
    )
    require(
        baseline.index.equals(outcomes.index) and baseline.index.equals(wide.index),
        "Different patient lists",
    )
    require(
        (baseline.Cr > 0).all()
        and baseline.gender.isin([1, 2]).all()
        and (baseline.age >= 18).all(),
        "Invalid source population",
    )
    diff = np.abs(jsn(baseline.Cr, baseline.age, baseline.gender) - wide[0])
    require(
        diff.notna().all() and diff.max() < 1e-6 and wide[0].eq(baseline.eGFR).all(),
        "Baseline mismatch",
    )
    keep = (outcomes["CKD progression_duration"] > 12) & wide[[0, 6, 12]].notna().all(
        axis=1
    )
    require(b.index.equals(keep[keep].index), "Eligibility mismatch")
    require(
        np.allclose(b, baseline.loc[b.index, BASE], equal_nan=True),
        "Source baseline mismatch",
    )
    require(
        np.allclose(
            h.pivot(index="member_key", columns="visit_month", values="egfr"),
            wide.loc[b.index, [0, 6, 12]],
        ),
        "Source history mismatch",
    )
    src = (
        pd.read_csv(root / "outcomes/source_events.csv")
        .set_index("member_key", verify_integrity=True)
        .sort_index()
    )
    require(
        src.index.equals(outcomes.index)
        and np.allclose(src, outcomes[src.columns], equal_nan=True),
        "Outcome mismatch",
    )
    return dict(
        total=len(wide),
        eligible=len(y),
        early_exit_or_event=int((outcomes["CKD progression_duration"] <= 12).sum()),
        incomplete_history=int(
            ((outcomes["CKD progression_duration"] > 12) & ~keep).sum()
        ),
        baseline_jsn_max_error=float(diff.max()),
        followup_equation="study assumption only",
        observed_by_month=wide.count().to_dict(),
        labels=y.status.value_counts().to_dict(),
        clinical_missing=b.isna().sum().to_dict(),
    )
