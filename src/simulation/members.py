"""Standalone simulation fixtures. No dependency on patient records."""

from pathlib import Path
import numpy as np
import pandas as pd


def generate(out):
    out.mkdir(exist_ok=True)
    rng = np.random.default_rng(763)
    tables = {
        k: []
        for k in [
            "enrollment",
            "claims",
            "labs",
            "clinical",
            "pharmacy",
            "social",
            "workflow_cases",
        ]
    }
    for i in range(120):
        key = f"SIM{i+1:04d}"

        def record(table, **fields):
            tables[table].append(dict(member_key=key, synthetic=1, **fields))

        route = [
            "outside_scope",
            "no_test_record",
            "incomplete_testing",
            "abnormal_no_diagnosis",
            "known_ckd",
            "known_ckd",
        ][min(i // 15, 5)]
        age = int(rng.integers(38, 77))
        female = i % 2
        known = route == "known_ckd"
        blocker = ["unknown", "none_reported", "transport", "language", "cost"][i % 5]
        record(
            "enrollment",
            age_m0=age,
            sex="F" if female else "M",
            start_month=0,
            end_month=12,
        )
        record("social", reported_barrier=blocker)
        record(
            "claims",
            month=0,
            diabetes=int(i >= 15 and i % 2 == 0),
            hypertension=int(i >= 15 and i % 2 == 1),
            ckd_code=int(known),
        )
        scenario = "none"
        if known:
            scenario = ["stabilizing", "continuing_decline", "no_repeat"][i % 3]
            record("pharmacy", class_name="SGLT2i", fill_month=6, assumed_start_month=6)
        record(
            "workflow_cases",
            expected_route=route,
            simulation_pattern=scenario,
            requires_nurse_approval=int(i >= 15),
            mock_task=["none", "pending_review", "approved_open", "approved_completed"][
                0 if i < 15 else 1 + i % 3
            ],
        )
        if i < 30:
            continue
        base = rng.uniform(49, 76) if known else (52 if i >= 45 else 85)
        pre = rng.normal(-0.24, 0.24)
        dip = rng.normal(-7, 1.5)
        post = rng.normal(0.42 if scenario == "stabilizing" else -1.75, 0.42)
        for t in range(13):
            if scenario == "no_repeat" and t > 7:
                break
            if not known and t not in (0, 6, 12):
                continue
            v = base + pre * min(t, 6) + rng.normal(0, 0.65)
            if known:
                v += dip * min(max(t - 6, 0), 1) + post * max(t - 7, 0)
            k, alpha = (0.7, -0.241) if female else (0.9, -0.302)
            years = age + t // 12
            scale = 142 * 0.9938**years * (1.012 if female else 1)
            # Generate a mock lab from a simulated trajectory, never from a real patient's eGFR.
            cr = k * (v / scale) ** (1 / (-1.2 if v < scale else alpha))
            factor = 88.4 if t % 2 else 1
            raw = round(cr * factor, 4)
            cr = raw / factor
            epi = scale * min(cr / k, 1) ** alpha * max(cr / k, 1) ** -1.2
            legacy = 175 * cr**-1.154 * years**-0.203 * (0.742 if female else 1)
            uacr = None if i < 45 else float(rng.lognormal(4.6, 0.6))
            record(
                "labs",
                month=t,
                age=years,
                creatinine=raw,
                unit="umol/L" if t % 2 else "mg/dL",
                equation="MDRD" if t < 6 else "CKD-EPI 2021",
                reported_egfr=legacy if t < 6 else epi,
                standardized_cr=cr,
                egfr_2021=epi,
                uacr_mg_g=uacr,
                g_band=["G5", "G4", "G3b", "G3a", "G2", "G1"][
                    np.digitize(epi, [15, 30, 45, 60, 90])
                ],
                a_band=(
                    "unknown"
                    if uacr is None
                    else ("A1" if uacr < 30 else "A2" if uacr <= 300 else "A3")
                ),
            )
            record(
                "clinical",
                month=t,
                sbp=int(rng.integers(107, 171)),
                hba1c=round(rng.uniform(5, 9), 1),
            )
    for table, records in tables.items():
        pd.DataFrame(records).to_csv(
            out / (table + ".csv"), index=False, float_format="%.9g"
        )
    return tables
