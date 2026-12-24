"""Research rules. No automatic diagnosis or medication decisions."""

import numpy as np
import pandas as pd


def jsn(cr, age, gender):
    return 194 * cr ** (-1.094) * age ** (-0.287) * np.where(gender == 2, 0.739, 1.0)


def g(x):
    return (
        None
        if pd.isna(x)
        else ["G5", "G4", "G3b", "G3a", "G2", "G1"][
            np.searchsorted([15, 30, 45, 60, 90], x, side="right")
        ]
    )


def a(x):
    return None if pd.isna(x) else "A1" if x < 30 else "A2" if x <= 300 else "A3"


def grid(gc, ac):
    if not gc or not ac:
        return "unknown"
    i = {"G1": 0, "G2": 0, "G3a": 1, "G3b": 2, "G4": 3, "G5": 3}[gc]
    return ["low", "moderate", "high", "very_high"][min(3, i + int(ac[1]) - 1)]


def persist(times, abnormal, acute=False):
    if acute:
        return "clinical_review"
    if len(times) < 2:
        return "insufficient_history"
    times = list(times)
    abnormal = list(abnormal)

    def enough(x, y):
        return (
            y - x >= 3
            if isinstance(x, (int, float, np.integer, np.floating))
            else y >= x + pd.DateOffset(months=3)
        )

    if not enough(times[0], times[-1]):
        return "insufficient_history"
    if not abnormal[-1]:
        return "not_demonstrated"
    first = max([i + 1 for i, b in enumerate(abnormal) if not b], default=0)
    if enough(times[first], times[-1]):
        return "persistence_supported"
    return "clinical_review" if any(abnormal[:first]) else "insufficient_history"
