"""Baseline equation check. Follow-up results use one consistent source series."""

import hashlib
import pandas as pd
import numpy as np


def read_workbook(src):
    baseline, visits, outcomes = pd.read_excel(
        src, sheet_name=["Baseline", "Scheduled results", "Outcomes"], dtype={"ID": str}
    ).values()
    assert all(t.ID.notna().all() for t in (baseline, visits, outcomes))
    assert (
        set(baseline.ID) == set(visits.ID) == set(outcomes.ID)
        and baseline.ID.is_unique
        and outcomes.ID.is_unique
    )
    assert not visits.duplicated(["ID", "visit_month"]).any()
    baseline = baseline.set_index("ID").sort_index()
    outcomes = outcomes.set_index("ID").loc[baseline.index]
    history = visits.pivot(index="ID", columns="visit_month", values="eGFR").loc[
        baseline.index, [0, 6, 12]
    ]
    assert np.allclose(history[0], baseline.eGFR) and (history.dropna() > 0).all().all()
    assert (
        baseline.gender.isin([1, 2]).all()
        and (baseline.Cr > 0).all()
        and (baseline.age >= 18).all()
    )
    return baseline, history, outcomes


def calculate_ckd_epi(baseline):
    female = baseline.gender.eq(2)
    ratio = baseline.Cr / np.where(female, 0.7, 0.9)
    epi = (
        142
        * np.minimum(ratio, 1) ** np.where(female, -0.241, -0.302)
        * np.maximum(ratio, 1) ** -1.2
        * 0.9938**baseline.age
        * np.where(female, 1.012, 1)
    )
    assert np.allclose(epi, baseline.egfr_ckd_epi_2021)
    return epi


def member_keys(baseline):
    ids = pd.Series(
        [
            "PM" + hashlib.sha256(("route-v1-" + x).encode()).hexdigest()[:12]
            for x in baseline.index
        ],
        index=baseline.index,
    )
    assert ids.is_unique
    return ids
