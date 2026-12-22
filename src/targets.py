"""Define study eligibility at month 12 and follow outcomes to month 24."""

import pandas as pd
import numpy as np


def landmark(outcomes, history):
    event = outcomes["CKD progression"]
    end = outcomes["CKD progression_duration"]
    assert (
        event.isin([0, 1]).all()
        and (end > 0).all()
        and not ((outcomes.death == 1) & (outcomes.death_duration < end)).any()
    )
    first = pd.concat(
        [
            outcomes["50%eGFR_duration"].where(outcomes["50%eGFR_reached"] == 1),
            outcomes.RRT_duration.where(outcomes.RRT == 1),
        ],
        axis=1,
    ).min(axis=1)
    assert (
        event.eq(1).equals(first.notna())
        and (end[event == 1] == first[event == 1]).all()
    )
    # No use of post-landmark values, including the workbook's baseline 12-month label.
    reason = pd.Series(
        np.select(
            [end.le(12), history.isna().any(axis=1)],
            ["event_or_followup_ended_by_12", "missing_history"],
            default="included",
        ),
        index=outcomes.index,
    )
    eligible_ids = outcomes.index[reason.eq("included")]
    labels = pd.DataFrame(index=eligible_ids)
    labels["months_observed"] = (end.loc[eligible_ids] - 12).clip(upper=12)
    labels["event"] = (
        event.loc[eligible_ids].eq(1) & end.loc[eligible_ids].le(24)
    ).astype(int)
    labels["status"] = np.select(
        [
            labels.event.eq(1),
            outcomes.loc[eligible_ids, "death"].eq(1)
            & outcomes.loc[eligible_ids, "death_duration"].eq(end.loc[eligible_ids])
            & end.loc[eligible_ids].le(24),
            labels.months_observed.lt(12),
        ],
        ["progression", "death_at_followup_end", "censored_early"],
        default="no_event_through_horizon",
    )
    assert labels.months_observed.between(1, 12).all()
    return reason, labels
