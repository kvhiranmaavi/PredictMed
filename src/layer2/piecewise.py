"""Medication associations in simulated data only. No causal or prescribing rule."""

import numpy as np
import pandas as pd

from .lmm import conditional, fit_mixed
from ..layer1.incoming import provenance
from ..layer1.cohort import require

WINDOWS = {"SGLT2i": 14, "ARB": 28, "ACEi": 28}


def design(days, window):
    days = np.asarray(days, dtype=float)
    return np.c_[
        np.ones(len(days)),
        np.minimum(days, 0) / 365.25,
        np.clip(days / window, 0, 1),
        np.maximum(days - window, 0) / 365.25,
    ]


def trusted_source(source, mode):
    if not isinstance(source, str):
        return False
    allowed = {"confirmed_initiation", "clinician_confirmed"}
    if mode == "simulation":
        allowed.add("simulated_record")
    return source.strip() in allowed


def episodes(timeline, members, medications, windows=None, *, mode="clinical",
             extended=False, diagnostics=None):
    provenance(mode, timeline, members, medications)
    require(mode == "simulation" or not extended, "Extended candidate is simulation only")
    require(not extended or diagnostics is not None, "Extended fit requires explicit diagnostic output")
    windows = windows or WINDOWS
    records = []
    data = []
    for p in members.itertuples():
        key = p.member_key
        med = medications.loc[
            (medications.member_key == key)
            & (pd.to_datetime(medications.available_at) <= p.as_of)
        ].copy()
        med["when"] = pd.to_datetime(med.event_date, errors="coerce")
        med = med[med.when.isna() | (med.when <= p.as_of)].sort_values("when")
        labs = timeline.loc[
            (timeline.member_key == key)
            & timeline.egfr.notna()
            & (timeline.date <= p.as_of)
        ].sort_values("date")

        def add(status, **fields):
            row = dict(
                member_key=key,
                status=status,
                independent_review=bool(p.sudden_drop_review or p.event_flags),
                **fields,
            )
            records.append(row)
            return row

        if med.empty:
            add("not_applicable")
            continue
        if med.when.isna().any() or not med.get("source", pd.Series(None, index=med.index)).map(lambda s: trusted_source(s, mode)).all():
            add("unknown_start_date")
            continue
        starts = med[med.event.isin(["start", "restart", "dose_change"])]
        if starts.empty:
            add("no_start_record")
            continue
        for e in starts.itertuples():
            t = e.when
            row = add(
                "insufficient_followup",
                event_id=e.event_id,
                start=t,
                drug_class=e.drug_class,
                event=e.event,
                dose_mg=e.dose_mg,
                source=e.source,
            )
            if e.drug_class not in windows:
                row["status"] = "unsupported_class"
                continue
            if t < p.as_of - pd.DateOffset(years=1):
                row["status"] = "insufficient_history"
                continue
            prior = med[(med.medication_id == e.medication_id) & (med.when < t)]
            later = med[(med.medication_id == e.medication_id) & (med.when > t)]
            stop = later.when.min() if len(later) else p.as_of + pd.Timedelta(days=1)
            row["until_exclusive"] = stop
            overlapping = False
            for _, drug in med[med.medication_id != e.medication_id].groupby(
                "medication_id"
            ):
                active = drug[drug.when <= t]
                if (len(active) and active.iloc[-1].event != "stop") or (
                    (drug.when >= t) & (drug.when < stop) & (drug.event != "stop")
                ).any():
                    overlapping = True
            if overlapping:
                row["status"] = "confounded_trajectory"
                continue
            if "AKI" in p.event_flags:
                row["status"] = "aki_review_required"
                continue
            if p.eligibility in ("outside_scope", "data_review"):
                row["status"] = "clinical_review_required"
                continue
            if (
                med[(med.medication_id == e.medication_id) & (med.when == t)].shape[0]
                > 1
            ):
                row["status"] = "conflicting_events"
                continue
            segment = labs[labs.date < stop]
            if len(prior):
                segment = segment[segment.date > prior.when.max()]
            d = (segment.date - t).dt.days.to_numpy()
            y = segment.egfr.to_numpy()
            window = windows[e.drug_class]
            before = d < 0
            early = (d >= 1) & (d <= window)
            post = d > window
            row.update(
                pre_n=int(before.sum()),
                early_n=int(early.sum()),
                post_n=int(post.sum()),
                window_days=window,
            )
            if before.sum() < 2 or d[before][-1] < -45:
                row["status"] = "insufficient_history"
                continue
            if not early.any():
                continue
            base = y[before][-1]
            low = y[early].min()
            dip = low - base
            row.update(
                pre_slope_observed=np.polyfit(d[before] / 365.25, y[before], 1)[0],
                initial_change=dip,
                initial_pct=100 * dip / base,
                reference_egfr=base,
                early_low=low,
            )
            if post.sum() < 2 or np.ptp(d[post]) < 28:
                continue
            late = y[post]
            change = late[-1] - low
            row["recovery_pct"] = 100 * change / (-dip) if dip < -1 else np.nan
            if np.all(np.diff(late) <= 0) and change < -1:
                pattern = "continued_decline"
            elif dip >= -1:
                pattern = "no_material_dip"
            elif np.all(late[-2:] > low + 1):
                pattern = "dip_with_recovery"
            elif np.ptp(late) <= 1 and abs(change) <= 1:
                pattern = "dip_with_stabilization"
            else:
                pattern = "indeterminate"
            row.update(
                pattern=pattern,
                status="estimation_unreliable",
                independent_review=bool(
                    row["independent_review"]
                    or pattern == "continued_decline"
                    or dip / base <= -0.30
                ),
            )
            x = design(d, window)
            if np.linalg.matrix_rank(x) == 4:
                data.append((row, x, y))
    if mode != "simulation":
        return pd.DataFrame(records), dict(converged=False, reason="simulation fit only")
    if len(data) < 6:
        return pd.DataFrame(records), dict(
            converged=False, reason="too few complete episodes"
        )
    X = np.vstack([x for _, x, _ in data])
    Y = np.concatenate([y for _, _, y in data])
    groups = np.concatenate([[i] * len(y) for i, (_, _, y) in enumerate(data)])
    # Each complete episode has its own intercept, dip and post-window slope.
    cols = [0, 1, 2, 3] if extended else [0, 2, 3]
    if diagnostics is not None:
        diagnostics.update(y=Y, x=X, groups=groups)
    try:
        model = fit_mixed(Y, X, X[:, cols], groups)
    except ValueError as ex:
        return pd.DataFrame(records), dict(converged=False, reason=str(ex))
    model.update(
        random_columns=cols, windows=windows, synthetic_only=True, n_episodes=len(data),
        diagnostic_only=extended, supported_for_demo=not extended
    )
    for row, x, y in data:
        delta, cov, res = conditional(model, x, x[:, cols], y)
        beta = model["beta"].copy()
        beta[cols] += delta
        sd = np.sqrt(cov[-1, -1])
        row.update(
            status="diagnostic_only" if extended else "estimated",
            fixed_pre_slope=model["beta"][1],
            diagnostic_pre_slope=beta[1] if extended else np.nan,
            pre_sd=np.sqrt(cov[1, 1]) if extended else np.nan,
            modeled_change=beta[2],
            change_sd=np.sqrt(cov[-2, -2]),
            post_slope=beta[3],
            post_sd=sd,
            post_low=beta[3] - 1.96 * sd,
            post_high=beta[3] + 1.96 * sd,
            residual_rmse=np.sqrt(np.mean(res**2)),
        )
    return pd.DataFrame(records), model
