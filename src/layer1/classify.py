"""G categories and repeat low readings. Protein and albumin are distinct."""

import pandas as pd
import numpy as np


def g_band(v):
    return np.digitize(v, [15, 30, 45, 60, 90])


def repeated_low(observations):
    return ((observations[12] < 60) & (observations[6] < 60)).astype(int)


def classify(history):
    timeline = history.stack(future_stack=True).rename("egfr_source").reset_index()
    timeline["g_category"] = np.where(
        timeline.egfr_source.isna(),
        "unknown",
        np.array(["G5", "G4", "G3b", "G3a", "G2", "G1"])[g_band(timeline.egfr_source)],
    )
    timeline["source"] = "ROUTE_modified"
    timeline["a_category"] = "unavailable"
    return timeline
