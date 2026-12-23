"""Synthetic workflow tests and reusable fixed-schedule research inference."""

import json

import joblib
import numpy as np
import pandas as pd

from .layer1.cohort import baseline, digest, require
from .layer1.incoming import anchors, model_history, prepare, provenance
from .layer2.features import forest_input, transform
from .layer2.lmm import fit_lmm, trajectory
from .layer2.piecewise import episodes
from .layer3.training import dump, predict


def score_ready(patients, labs, base, events, models, *, mode="clinical", on_scored=None):
    provenance(mode, patients, labs, base, events)
    if mode == "clinical":
        require(events is not None, "Clinical event history required")
    # Only call with trusted local model artifacts, never an uploaded pickle.
    metadata = json.loads((models / "model_metadata.json").read_text())
    for name in ["rsf_model.joblib", "preprocessing.joblib"]:
        require(
            digest(models / name) == metadata["hashes"][name], "Unmatched artifacts"
        )
    prep = joblib.load(models / "preprocessing.joblib")
    rsf = joblib.load(models / "rsf_model.joblib")
    fields = json.loads((models / "selected_features.json").read_text())
    require(fields == list(rsf.feature_names_in_), "Model feature order mismatch")
    tl, mem, log = prepare(patients, labs, events, mode=mode)
    mem["risk_12m"] = np.nan
    require(base.member_key.is_unique, "Duplicate baseline")
    for i, row in mem.iterrows():
        if mode == "clinical":
            patient = patients.loc[patients.member_key == row.member_key].iloc[0]
            if pd.isna(patient.get("cohort_compatible")) or patient.get("cohort_compatible") != 1:
                mem.at[i, "eligibility"] = "withheld: incompatible_population"
                mem.at[i, "reason"] = "incompatible_population"
                continue
        if row.eligibility != "schedule_ready":
            continue
        raw = base[base.member_key == row.member_key]
        try:
            require(len(raw) == 1, "baseline_absent")
            start = anchors(row.as_of)[0]
            if mode == "clinical":
                snapshot = raw.iloc[0]
                when = pd.to_datetime(snapshot.get("baseline_date"), errors="coerce")
                known = pd.to_datetime(snapshot.get("available_at"), errors="coerce")
                require(pd.notna(known) and known <= row.as_of, "baseline_unavailable_as_of_cutoff")
                require(when == start, "invalid_baseline_date")
            try:
                b = baseline(raw)
            except (ValueError, TypeError, KeyError) as exc:
                raise ValueError("invalid_baseline") from exc
            h = model_history(tl, row)
            first = tl[
                (tl.member_key == row.member_key)
                & (tl.date == start)
            ].iloc[0]
            from .layer1.rules import jsn

            require(
                b.gender.iloc[0] == first.gender
                and b.age.iloc[0] == first.age
                and abs(
                    float(jsn(b.Cr.iloc[0], first.age, b.gender.iloc[0])) - first.egfr
                )
                <= 0.1,
                "baseline_disagreement",
            )
            x, diagnostics = transform(b, h, prep)
            inputs = forest_input(x, prep, fields, rsf)
            mem.at[i, "risk_12m"] = predict(rsf, inputs)[0]
            mem.at[i, "eligibility"] = "research_scored"
            if on_scored is not None:
                on_scored(row.member_key, inputs, diagnostics, rsf)
        except (ValueError, KeyError) as exc:
            mem.at[i, "reason"] = str(exc)
            mem.at[i, "eligibility"] = "withheld: " + str(exc)
    return mem, tl, log


def demo(root, out, scoring, manifest):
    read = lambda name: pd.read_csv(root / "simulation" / (name + ".csv"))
    tl, mem, log = prepare(
        read("patients"), read("laboratory_results"), read("clinical_events"), mode="simulation"
    )
    tl.to_csv(out / "workflow_timeline.csv", index=False)
    mem.to_csv(out / "workflow_readiness.csv", index=False)
    log.to_csv(out / "measurement_audit.csv", index=False)
    # The synthetic records never participate in fitting the clinical LMM.
    if scoring:
        models = out / "models"
        require(
            json.loads((models / "model_metadata.json").read_text())["manifest"]
            == manifest,
            "Dataset version mismatch",
        )
        d = json.loads((models / "lmm.json").read_text())
        d.update(beta=np.array(d["beta"]), D=np.array(d["D"]))
    else:
        data = pd.read_csv(root / "clinical/history.csv")
        data["years"] = data.visit_month / 12
        d = fit_lmm(data)
    trends = []
    for m in mem.itertuples():
        f = tl[tl.member_key == m.member_key]
        v = f.dropna(subset=["egfr"])
        u = f.dropna(subset=["uacr"])
        row = dict(member_key=m.member_key, eligibility=m.eligibility)
        if m.eligibility in ("outside_scope", "data_review"):
            row["status"] = "withheld"
        else:
            times = (v.date - v.date.min()).dt.days.to_numpy() / 365.25
            row.update(trajectory(d, times, v.egfr))
            if len(times):
                row.update(
                    staleness_days=(m.as_of - v.date.max()).days,
                    max_gap_days=np.diff(times).max() * 365.25
                    if len(times) > 1
                    else None,
                )
            if len(u) >= 2:
                ut = (u.date - u.date.min()).dt.days.values / 365.25
                row["uacr_log1p_slope"] = np.polyfit(ut, np.log1p(u.uacr), 1)[0]
                row["uacr_latest"] = u.uacr.iloc[-1]
        trends.append(row)
    pd.DataFrame(trends).to_csv(out / "workflow_trends.csv", index=False)
    piece, model = episodes(tl, mem, read("medications"), mode="simulation")
    piece.to_csv(out / "medication_episodes.csv", index=False)
    dump(out / "piecewise_demo.json", model)
    print(
        "Synthetic workflow cases",
        len(mem),
        "piecewise status",
        piece.status.value_counts().to_dict(),
        flush=True,
    )
    if scoring:
        raw = read("model_input/baseline")
        scores, vis, _ = score_ready(
            read("replay/patients"),
            read("replay/laboratory_results"),
            raw,
            None,
            models, mode="simulation",
        )
        ref = read("model_input/history")
        for k, rows in vis.groupby("member_key"):
            require(
                np.allclose(rows.egfr, ref[ref.member_key == k].egfr),
                "Replay normalization error",
            )
        scores["synthetic_only"] = True
        scores.to_csv(out / "replay_predictions.csv", index=False)
        require(scores.risk_12m.between(0, 1).all(), "Unexpected replay abstention")
        print("Synthetic patients scored:", len(scores))
