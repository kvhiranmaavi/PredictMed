import os
import tempfile
import unittest as u
from pathlib import Path

import numpy as np
import pandas as pd

from main import cohort, locate, reconcile, verify
from src.layer1.incoming import model_history, normalize, prepare
from src.layer1.rules import a, g, grid, jsn, persist
from src.layer2.features import fit_features, transform
from src.layer2.lmm import trajectory
from src.layer2.piecewise import episodes
from src.layer3.training import fit, folds, predict, weights


class Rules(u.TestCase):
    def test_jsn(self):
        self.assertAlmostEqual(float(jsn(1.3, 60, 1)), 44.95917089, 6)
        self.assertAlmostEqual(float(jsn(1.2, 74, 2)), 34.146986, 5)

    def test_grid(self):
        self.assertEqual(grid("G3a", "A3"), "very_high")
        self.assertEqual(grid("G1", None), "unknown")
        self.assertEqual(grid("G4", "A1"), "very_high")

    def test_chronicity(self):
        days = pd.to_datetime(["2024-01-01", "2024-04-01"])
        self.assertEqual(persist(days, [1, 1]), "persistence_supported")
        self.assertEqual(persist([0, 2], [1, 1]), "insufficient_history")
        self.assertEqual(persist([0, 4], [1, 0]), "not_demonstrated")
        self.assertEqual(persist([0, 1, 4], [1, 0, 1]), "clinical_review")
        self.assertEqual(persist(days, [1, 1], True), "clinical_review")

    def test_ipcw_inclusive_horizon(self):
        data = pd.DataFrame(dict(time_months=[1, 2, 12, 12], event=[1, 0, 1, 0]))
        np.testing.assert_allclose(weights(data, data), [1, 0, 1.5, 1.5])

    def test_unit_aliases(self):
        for unit in ["umol/L", "µmol/L", "μmol/L"]:
            self.assertAlmostEqual(normalize("Cr", 88.4, unit)[0], 1.0)
        self.assertEqual(normalize("Cr", np.inf, "mg/dL")[1], "invalid")

    def test_invalid_times(self):
        with self.assertRaises(ValueError):
            trajectory({}, [0, 0], [20, 30])


class Linked(u.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        path = Path(tmp.name)
        cls.r = locate(os.environ.get("PREDICTMED_DATA"), tmp.name)
        verify(cls.r)
        cls.b, cls.h, cls.y = cohort(cls.r, path)
        cls.audit = reconcile(cls.r, cls.b, cls.h, cls.y)
        rd = lambda n: pd.read_csv(cls.r / ("simulation/" + n + ".csv"))
        cls.t, cls.m, cls.log = prepare(
            rd("patients"), rd("laboratory_results"), rd("clinical_events"), mode="simulation"
        )
        cls.e, cls.pm = episodes(cls.t, cls.m, rd("medications"), mode="simulation")
        cls.prep, cls.x, cls.diag, _ = fit_features(cls.b, cls.h)

    def test_boundaries(self):
        for row in pd.read_csv(self.r / "test_only/boundaries.csv").itertuples():
            val, code = normalize(row.test_code, row.value, row.unit)
            if code != "ok":
                self.assertEqual(row.expected, code)
            elif row.test_code == "Cr":
                self.assertAlmostEqual(val, 1)
            else:
                self.assertEqual(
                    (a if row.test_code == "UACR" else g)(val), row.expected
                )

    def test_counts(self):
        self.assertEqual(self.audit["total"], 1138)
        self.assertEqual(len(self.b), 747)
        self.assertEqual(self.y.event.sum(), 78)
        self.assertEqual((self.y.status == "early_censored").sum(), 61)

    def test_source_isolation(self):
        self.assertTrue(self.b.index.str.startswith("R").all())
        self.assertFalse(
            set(self.x)
            & {
                "event",
                "member_key",
                "time_months",
                "progression_within_12m",
                "is_synthetic",
            }
        )

    def test_patient_splits(self):
        seen = []
        for tr, va in folds(self.y, 5, 43):
            self.assertFalse(set(tr) & set(va))
            seen.extend(va)
        self.assertCountEqual(seen, self.b.index)

    def test_49(self):
        self.assertEqual(self.x.shape, (747, 49))
        self.assertTrue(np.isfinite(self.x.values).all())
        self.assertNotIn("span_months", self.prep["modes"]["expanded"])
        self.assertTrue(self.x.baseline_upcr_missing.sum() > 0)

    def test_freeze_transform(self):
        b = self.b.iloc[:6].copy()
        h = self.h[self.h.member_key.isin(b.index)]
        b["UPCR"] = np.nan
        x, _ = transform(b, h, self.prep)
        self.assertTrue(x.baseline_upcr.eq(self.b.UPCR.median()).all())
        np.testing.assert_allclose(x.lmm_slope_year, self.x.lmm_slope_year.iloc[:6])

    def test_rsf_fit(self):
        model = fit(self.x, self.y, dict(n_estimators=5, min_samples_leaf=10), 1)
        scores = predict(model, self.x.iloc[:10])
        self.assertTrue(((scores >= 0) & (scores <= 1)).all())

    def test_lmm(self):
        m = self.prep["lmm"]
        self.assertTrue(m["converged"])
        self.assertTrue((self.diag.slope_sd > 0).all())
        self.assertTrue((self.diag.slope_low < self.diag.slope_high).all())
        self.assertTrue(
            np.allclose(self.diag.random_slope + m["beta"][1], self.diag.lmm_slope_year)
        )

    def test_irregular(self):
        m = self.prep["lmm"]
        one = trajectory(m, [0], [60])
        two = trajectory(m, [0, 0.1], [60, 55])
        many = trajectory(m, [0, 0.1, 0.8, 1.2], [60, 55, 54, 52])
        self.assertEqual(one["status"], "insufficient_history")
        self.assertTrue(two["short_span"])
        self.assertGreater(two["slope_sd"], many["slope_sd"])

    def test_workflow_expectations(self):
        exp = pd.read_csv(self.r / "test_only/expected_results.csv").set_index(
            "member_key"
        )
        v = self.m.set_index("member_key").loc[exp.index]
        self.assertEqual(len(v), 120)
        self.assertTrue(v.visible_raw_egfr.eq(exp.expected_visible_egfr_count).all())
        self.assertTrue(v.n_uacr.gt(0).eq(exp.expected_uacr_available).all())
        for k in ["duplicate", "conflict"]:
            self.assertTrue(v["flags"].str.contains(k).eq(exp["expect_" + k]).all())

    def test_aki_and_eligibility(self):
        m = self.m.set_index("member_key")
        for i in ["S0026", "S0027", "S0028"]:
            self.assertEqual(m.at[i, "eligibility"], "outside_scope")
        self.assertTrue(m.at["S0023", "sudden_drop_review"])
        self.assertEqual(m.at["S0023", "eligibility"], "clinical_review")
        self.assertEqual(m.at["S0024", "egfr_chronicity"], "persistence_supported")

    def test_equation_fallback(self):
        self.assertIn(
            "reported_JSN", self.t[self.t.member_key == "S0018"].method.tolist()
        )
        self.assertIn(
            "no_comparable_egfr", self.t[self.t.member_key == "S0019"].method.tolist()
        )
        other = self.t[self.t.reported_equation == "CKD_EPI_2021"]
        self.assertEqual(len(other), 4)
        self.assertTrue(other.method.eq("recalculated_JSN").all())

    def test_piecewise(self):
        self.assertTrue(self.pm["converged"])
        for label in [
            "dip_with_recovery",
            "dip_with_stabilization",
            "continued_decline",
            "no_material_dip",
        ]:
            self.assertEqual(self.e.pattern.eq(label).sum(), 4)
        self.assertTrue(
            self.e.loc[
                self.e.pattern == "continued_decline", "independent_review"
            ].all()
        )
        self.assertTrue(self.e.loc[self.e.status == "estimated", "post_sd"].gt(0).all())

    def test_episode_safety(self):
        self.assertTrue(
            {
                "unknown_start_date",
                "confounded_trajectory",
                "insufficient_followup",
                "insufficient_history",
                "aki_review_required",
            }
            <= set(self.e.status)
        )
        self.assertTrue({"restart", "dose_change"} <= set(self.e.event))

    def test_dates(self):
        p = pd.read_csv(self.r / "simulation/replay/patients.csv")
        l = pd.read_csv(self.r / "simulation/replay/laboratory_results.csv")
        for c in pd.read_csv(self.r / "test_only/history_cases.csv").itertuples():
            t, m, _ = prepare(
                p[p.member_key == c.member_key].assign(prediction_date=c.as_of),
                l[l.member_key == c.member_key], mode="simulation",
            )
            self.assertEqual(m.iloc[0].n_egfr, c.expected_egfr_count)
            self.assertEqual(
                m.iloc[0].eligibility == "schedule_ready", bool(c.model_ready)
            )
            if c.model_ready:
                self.assertEqual(len(model_history(t, m.iloc[0])), 3)
            else:
                with self.assertRaises(ValueError):
                    model_history(t, m.iloc[0])

    def test_upcr_not_uacr(self):
        self.assertEqual(self.m.set_index("member_key").at["S0022", "n_uacr"], 0)

    def test_no_lookahead(self):
        self.assertFalse((self.log.available_at > "2026-01-01").any())
        self.assertTrue(
            self.log[self.log.available_at > "2026-01-01"]
            .reason.eq("outside_window")
            .all()
        )
        self.assertTrue(self.t.date.le("2026-01-01").all())
