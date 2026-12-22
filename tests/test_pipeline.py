import unittest
import json
from pathlib import Path
import pandas as pd
from src.layer1.classify import g_band
from src.layer3.predict import risk

ROOT = Path(__file__).resolve().parents[1]
D = ROOT / "data"


def load(name):
    return pd.read_csv(D / name, index_col="member_key")


class TestPipeline(unittest.TestCase):
    def test_g(self):
        self.assertEqual(list(g_band([14, 15, 30, 45, 60, 90])), list(range(6)))

    def test_timeline(self):
        a = load("layer1/timeline.csv")
        self.assertEqual(set(a.visit_month), {0, 6, 12})
        self.assertEqual(a.index.nunique(), 1138)
        self.assertTrue(a.a_category.eq("unavailable").all())

    def test_split(self):
        u = load("model_37/train_X.csv")
        v = load("model_37/test_X.csv")
        self.assertFalse(set(u.index) & set(v.index))
        self.assertEqual(u.shape, (629, 37))
        self.assertEqual(v.shape, (118, 37))
        self.assertFalse(any(x.startswith("sim_") for x in u))
        self.assertTrue(u.index.equals(load("model_37/train_y.csv").index))

    def test_model(self):
        m = json.loads((ROOT / "models/forest.json").read_text())
        self.assertEqual(len(m["trees"]), 400)
        self.assertTrue(0 <= risk(load("model_37/train_X.csv").iloc[0], m) <= 1)

    def test_demo(self):
        self.assertEqual(load("hybrid_demo/paired_53.csv").shape, (629, 53))
        d = load("simulation/piecewise_demo.csv")
        self.assertEqual(d.fit_status.eq("estimated").sum(), 40)
        self.assertTrue(d.synthetic.eq(1).all())
