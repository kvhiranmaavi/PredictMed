"""Independent regression probes. No clinical forest is fitted here."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import joblib
import numpy as np
import pandas as pd

from src.demo import score_ready
from src.layer1.cohort import baseline
from src.layer1.incoming import anchors, prepare, model_history
from src.layer2.features import transform, forest_input, screen, CANONICAL
from src.layer2.lmm import fit_mixed
from src.layer2.piecewise import episodes, trusted_source
from src.layer3.training import predict, save_partition

ROOT = Path(__file__).resolve().parents[1]
M = ROOT / "reference_run/models"
C = ROOT / "corrections"
D = Path(os.environ["PREDICTMED_DATA"])
if D.is_file() or not (D / "clinical").exists():
    D = ROOT.parents[1] / "PredictMed_Dataset_Linked/PredictMed_Dataset"


def sim(name):
    return pd.read_csv(D / "simulation" / (name + ".csv"))


def patient():
    return pd.DataFrame([dict(member_key="A", birth_date="1980-01-01", gender=1,
                              prediction_date="2026-01-01", cohort_compatible=1)])


def labs(dates=("2025-01-01", "2025-07-01", "2026-01-01")):
    return pd.DataFrame([dict(member_key="A", record_id=str(i), collected_at=date,
                              available_at=date, test_code="Cr", result_value=1.,
                              result_unit="mg/dL", assay="IDMS", lab_id="L",
                              specimen_id=str(i)) for i,date in enumerate(dates)])


def event(kind=None):
    df = pd.DataFrame([dict(member_key="A", event_type=kind, event_date="2025-04-01",
                            available_at="2025-04-02")])
    return df if kind else df.iloc[:0]


def snapshot():
    return sim("model_input/baseline").iloc[:1].drop(columns="is_synthetic").assign(
        member_key="A", baseline_date="2025-01-01", available_at="2025-01-01")


class Intake(unittest.TestCase):
    def assess(self, frame):
        return prepare(patient(), frame)[1].iloc[0]

    def test_cross_date_reuse(self):
        row = self.assess(labs().assign(specimen_id="one"))
        self.assertEqual(row.eligibility, "data_review")
        self.assertEqual(row.reason, "specimen_conflict")
        self.assertEqual(row.n_egfr, 1)

    def test_independent_labs(self):
        self.assertEqual(self.assess(labs().assign(lab_id=list("ABC"), specimen_id="one",
                                                   record_id="r")).eligibility, "schedule_ready")

    def test_hospital_namespace(self):
        self.assertEqual(self.assess(labs().assign(hospital_id=list("ABC"), specimen_id="x")).n_egfr, 3)

    def test_other_analytes(self):
        l = labs()
        u = l.assign(test_code="UACR", result_unit="mg/g", record_id=["u","v","w"])
        row = self.assess(pd.concat([l,u]))
        self.assertEqual((row.n_uacr, row.eligibility), (3, "schedule_ready"))

    def test_conflicting_specimen(self):
        row = self.assess(pd.concat([labs(), labs().iloc[:1].assign(result_value=2)]))
        self.assertIn("specimen_conflict", row.reason)
        self.assertEqual(row.eligibility, "data_review")

    def test_same_analyte_duplicate(self):
        row = self.assess(pd.concat([labs(), labs().iloc[:1].assign(record_id="new")]))
        self.assertEqual(row["flags"], "duplicate")
        self.assertEqual(row.n_egfr,3)

    def check_schedule(self, dates):
        p = patient().assign(prediction_date=dates[-1])
        self.assertEqual(anchors(dates[-1]), tuple(pd.to_datetime(dates)))
        t,m,_ = prepare(p,labs(dates))
        self.assertEqual(m.iloc[0].eligibility,"schedule_ready")
        np.testing.assert_allclose(model_history(t,m.iloc[0]).egfr,t.egfr)

    def test_feb29(self):
        self.check_schedule(["2023-02-28","2023-08-28","2024-02-29"])

    def test_feb28(self):
        self.check_schedule(["2024-02-28","2024-08-28","2025-02-28"])

    def test_month_end(self):
        self.check_schedule(["2023-08-31","2024-02-29","2024-08-31"])

    def test_year_transition(self):
        self.check_schedule(["2024-12-31","2025-06-30","2025-12-31"])

    def test_simulated_assay(self):
        with self.assertRaisesRegex(ValueError,"Simulated assay"):
            prepare(patient(),labs().assign(assay="IDMS_simulated"))

    def test_clinical_rejects_synthetic(self):
        with self.assertRaises(ValueError):
            prepare(patient().assign(is_synthetic=1),labs())

    def test_mixed_mode(self):
        with self.assertRaises(ValueError):
            prepare(patient().assign(is_synthetic=1),labs().assign(is_synthetic=[1,1,0]),mode="simulation")

    def test_direct_event_guard(self):
        with self.assertRaises(ValueError):
            score_ready(patient(),labs(),snapshot(),event("AKI").assign(is_synthetic=1),M)

    def test_direct_baseline_guard(self):
        with self.assertRaises(ValueError):
            score_ready(patient(),labs(),snapshot().assign(is_synthetic=1),event(),M)

    def test_incompatible_population(self):
        s = score_ready(patient().assign(cohort_compatible=0),labs(),snapshot(),event(),M)[0]
        self.assertEqual(s.reason.iloc[0],"incompatible_population")
        self.assertTrue(s.risk_12m.isna().all())

    def test_no_baseline(self):
        s = score_ready(patient(),labs(),snapshot().iloc[:0],event(),M)[0]
        self.assertEqual(s.reason.iloc[0],"baseline_absent")

    def test_invalid_baseline(self):
        s = score_ready(patient(),labs(),snapshot().assign(Cr=-1),event(),M)[0]
        self.assertEqual(s.reason.iloc[0],"invalid_baseline")

    def test_late_snapshot(self):
        s = score_ready(patient(),labs(),snapshot().assign(available_at="2026-02-01"),event(),M)[0]
        self.assertEqual(s.reason.iloc[0],"baseline_unavailable_as_of_cutoff")

    def test_delayed_result(self):
        frame = labs()
        frame.loc[2,"available_at"]="2026-02-01"
        tl,mem,log = prepare(patient(),frame)
        self.assertEqual((len(tl),len(log)),(2,2))
        self.assertIn("unavailable_as_of_cutoff",mem.iloc[0].reason)

    def test_future_exclusion(self):
        late = labs(["2026-01-02"]).assign(result_value=9999)
        future = event("dialysis").assign(available_at="2026-01-03")
        first = score_ready(patient(),labs(),snapshot(),event(),M)
        second = score_ready(patient(),pd.concat([labs(),late]),snapshot(),future,M)
        self.assertTrue(first[0].risk_12m.notna().all())
        for a,b in zip(first,second):
            pd.testing.assert_frame_equal(a,b)

    def test_assay_unknown(self):
        self.assertIn("unverified_assay",self.assess(labs().assign(assay="unknown")).reason)

    def test_equation_rejection(self):
        r=self.assess(labs().assign(test_code="eGFR",result_unit="mL/min/1.73m2",
                                    reported_equation="CKD_EPI_2021"))
        self.assertIn("unsupported_egfr_equation",r.reason)

    def test_missing_date(self):
        self.assertEqual(prepare(patient().assign(prediction_date=None),labs())[1].reason.iloc[0],
                         "missing_prediction_date")

    def test_event_reasons(self):
        for kind in ("transplant","dialysis","AKI"):
            self.assertIn(kind,prepare(patient(),labs(),event(kind))[1].reason.iloc[0])

    def test_underage(self):
        self.assertIn("unsupported_age",prepare(patient().assign(birth_date="2012-01-01"),labs())[1].reason.iloc[0])

    def test_short_history(self):
        self.assertIn("insufficient_observation_duration",self.assess(labs().iloc[1:]).reason)

    def test_invalid_result(self):
        self.assertIn("invalid_laboratory_result",self.assess(labs().assign(result_value=-1)).reason)

    def test_cli_guard(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)
            cmd=[sys.executable,str(ROOT/"predict.py"),"--models",str(M),"--output",str(path/"out")]
            for key,frame in dict(patients=patient(),labs=labs().assign(assay="IDMS_simulated"),
                                  baseline=snapshot(),events=event()).items():
                frame.to_csv(path/key,index=False)
                cmd.extend(["--"+key,str(path/key)])
            run=subprocess.run(cmd,capture_output=True,text=True)
            self.assertNotEqual(run.returncode,0)
            self.assertIn("Simulated assay",run.stderr)
            self.assertFalse((path/"out").exists())

class Features(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b=baseline(pd.read_csv(D/"clinical/baseline.csv")).sort_index()
        cls.h=pd.read_csv(D/"clinical/history.csv")
        cls.prep=joblib.load(M/"preprocessing.joblib")
        cls.rs=joblib.load(M/"rsf_model.joblib")
        cls.fields=json.loads((M/"selected_features.json").read_text())
        cls.x,_=transform(cls.b,cls.h,cls.prep)
        cls.ref=np.load(C/"original.npz")

    def test_semantics(self):
        np.testing.assert_array_equal(self.x.baseline_age,self.b.age)
        np.testing.assert_array_equal(self.x.baseline_sex_code,self.b.gender)

    def test_legacy_matrix(self):
        x=forest_input(self.x,self.prep,self.fields,self.rs)
        np.testing.assert_allclose(x,self.ref["x"],rtol=0,atol=1e-10)
        self.assertEqual(list(x),list(self.ref["fields"]))

    def test_747_predictions(self):
        x=forest_input(self.x,self.prep,self.fields,self.rs)
        self.assertEqual(x.shape,(747,36))
        np.testing.assert_allclose(predict(self.rs,x),self.ref["risk"],rtol=0,atol=1e-10)

    def test_order_guard(self):
        with self.assertRaises(ValueError):
            forest_input(self.x,self.prep,self.fields[::-1],self.rs)
        with self.assertRaises(ValueError):
            forest_input(self.x.iloc[:,::-1],self.prep,self.fields,self.rs)

    def test_source_order(self):
        new,_=transform(self.b.iloc[:,::-1],self.h,self.prep)
        pd.testing.assert_frame_equal(new,self.x)

    def test_canonical_schema(self):
        state,_,_=screen(self.x)
        state["lmm"]=self.prep["lmm"]
        self.assertEqual(state["schema_version"],CANONICAL)
        new,_=transform(self.b,self.h,state)
        pd.testing.assert_frame_equal(new,self.x)
        chosen=state["modes"]["core37"]
        result=forest_input(new,state,chosen,SimpleNamespace(feature_names_in_=chosen))
        self.assertEqual(list(result)[:2],["baseline_sex_code","baseline_age"])

    def test_missing_column(self):
        state,_,_=screen(self.x.assign(baseline_bmi=np.nan))
        for mode in state["modes"]:
            self.assertEqual(state["dropped"][mode]["baseline_bmi"],"entirely missing")
            self.assertNotIn("baseline_bmi",state["modes"][mode])

    def test_missing_diagnostics(self):
        from src.layer2.features import engineer
        raw,_=engineer(self.b,self.h,self.prep["lmm"])
        state,_,_=screen(raw)
        self.assertEqual([state["missing"]["baseline_"+s] for s in
                          ["bmi","hemoglobin","albumin","occult_blood"]],[82,2,8,9])
        self.assertEqual(len(raw.columns),49)

    def test_duplicate_column(self):
        state,_,_=screen(pd.DataFrame(dict(a=[1,2,3],b=[1,2,3])))
        self.assertEqual(state["dropped"]["expanded"]["b"],"exact duplicate of a")

    def test_rank_column(self):
        state,_,_=screen(pd.DataFrame(dict(a=[1,2,3],b=[1,4,9])))
        self.assertEqual(state["dropped"]["expanded"]["b"],"rank redundant with a")

    def test_nonfinite(self):
        with self.assertRaises(ValueError):
            screen(self.x.assign(baseline_bmi=np.inf))
        with self.assertRaises(ValueError):
            forest_input(self.x.assign(baseline_age=np.nan),self.prep,self.fields,self.rs)

    def test_partition_writer(self):
        state,_,_=screen(self.x.iloc[:3].assign(baseline_bmi=np.nan))
        state["lmm"]=self.prep["lmm"]
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)
            frame=pd.DataFrame({"risk":[.1],"loss":[.01]},index=["fixture"])
            save_partition(out,"writer_test",state,["a"],["fixture"],[frame])
            path=out/"partitions/writer_test"
            saved=json.loads((path/"state.json").read_text())
            self.assertIsNone(saved["medians"]["baseline_bmi"])
            self.assertTrue(saved["lmm"]["converged"])
            self.assertEqual(saved["seeds"]["outer"],43)
            self.assertEqual(pd.read_csv(path/"validation.csv").risk.iloc[0],.1)

    def test_12_replay(self):
        s=score_ready(sim("replay/patients"),sim("replay/laboratory_results"),
                      sim("model_input/baseline"),None,M,mode="simulation")[0].set_index("member_key").sort_index()
        self.assertEqual(list(s.index),list(self.ref["sim_keys"]))
        np.testing.assert_allclose(s.risk_12m,self.ref["sim"],rtol=0,atol=1e-10)


class Medication(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.t,cls.m,_=prepare(sim("patients"),sim("laboratory_results"),sim("clinical_events"),mode="simulation")
        cls.med=sim("medications")

    def blocked(self,value):
        rows,fit=episodes(self.t,self.m,self.med.assign(source=value),mode="simulation")
        self.assertFalse(fit["converged"])
        self.assertEqual(rows.status.eq("unknown_start_date").sum(),self.med.member_key.nunique())

    def test_null(self):
        self.blocked(None)

    def test_empty(self):
        self.blocked("")

    def test_whitespace(self):
        self.blocked("   ")

    def test_unknown(self):
        self.blocked("unknown")

    def test_unsupported(self):
        self.blocked("unverified_note")

    def test_fill_only(self):
        self.blocked("fill_only")

    def test_confirmed(self):
        self.assertTrue(trusted_source("confirmed_initiation","clinical"))
        self.assertFalse(trusted_source("simulated_record","clinical"))
        self.assertTrue(trusted_source("simulated_record","simulation"))

    def test_mixed_medication(self):
        with self.assertRaises(ValueError):
            episodes(self.t,self.m,self.med.assign(is_synthetic=0),mode="simulation")

    def test_120_workflows(self):
        self.assertEqual(len(self.m),120)
        self.assertEqual(self.m.eligibility.value_counts().to_dict(),
                         dict(insufficient_or_irregular_schedule=76,data_review=20,
                              outside_scope=12,clinical_review=8,schedule_ready=4))

    def test_default_and_extended(self):
        base,fit=episodes(self.t,self.m,self.med,mode="simulation")
        self.assertEqual(fit["random_columns"],[0,2,3])
        self.assertTrue(base.diagnostic_pre_slope.isna().all())
        rows,model=episodes(self.t,self.m,self.med,mode="simulation",extended=True,diagnostics={})
        self.assertTrue(model["diagnostic_only"])
        self.assertEqual(model["random_columns"],[0,1,2,3])
        selected=rows[rows.status=="diagnostic_only"]
        self.assertEqual(len(selected),16)
        self.assertGreater(selected.diagnostic_pre_slope.nunique(),1)
        self.assertTrue((selected.pre_sd>0).all())
        pd.testing.assert_series_equal(base.independent_review,rows.independent_review)
        pd.testing.assert_series_equal(base.pattern,rows.pattern)

    def test_fallback_optimizer(self):
        good=SimpleNamespace(converged=True,cov_re=np.eye(2),scale=1.,fe_params=np.ones(2))
        with patch("src.layer2.lmm.MixedLM") as mock:
            mock.return_value.fit.side_effect=[ValueError("unstable"),good]
            result=fit_mixed([1,2],np.eye(2),np.eye(2),[1,1])
        self.assertEqual(result["method"],"bfgs")
        self.assertEqual(result["attempts"],["unstable"])

