import csv
import json
import tempfile
import unittest
from pathlib import Path
from agents.linked_replay import convert, digest, reconcile_scores, read_csv, SOURCE_PATHS
from agents.detection.integration import DetectionService, synthetic_patient_bundle


def write_csv(path, rows):
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open("w",newline="") as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]))
        w.writeheader(); w.writerows(rows)


class LinkedReplayTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        patients=[]; labs=[]; baseline=[]; scores=[]
        for i in range(12):
            key=f"B{i:03d}"
            patients.append(dict(member_key=key,is_synthetic=1,birth_date="1980-01-01",gender=1,prediction_date="2026-01-01"))
            baseline.append(dict(member_key=key,is_synthetic=1))
            labs.append(dict(member_key=key,is_synthetic=1,record_id=key+"-lab",
                        collected_at="2026-01-01",available_at="2026-01-01",
                        test_code="eGFR",result_value=50,result_unit="mL/min/1.73m2",
                        reported_equation="JSN2009",assay=""))
            scores.append(dict(member_key=key,is_synthetic=1,synthetic_only=True,
                               as_of="2026-01-01",risk_12m=.1,eligibility="research_scored"))
        for name,rows in zip(SOURCE_PATHS,[patients,labs,baseline]):
            write_csv(self.root/name,rows)
        (self.root/"manifest.json").write_text(json.dumps({n:digest(self.root/n) for n in SOURCE_PATHS}))
        self.scores=self.root/"scores.csv"
        write_csv(self.scores,scores)

    def test_converts_without_inventing_clinical_facts(self):
        b,x=convert(self.root)
        self.assertEqual(len(b["tables"]["patients"]),12)
        self.assertFalse(b["tables"]["conditions"])
        self.assertFalse(b["tables"]["ml_contexts"])
        self.assertFalse(b["tables"]["enrollments"])
        self.assertIsNone(b["tables"]["patients"][0]["deceased_status"])
        self.assertEqual(b["tables"]["lab_observations"][0]["egfr_equation"],"JSN2009")
        self.assertIsNone(b["tables"]["lab_observations"][0]["specimen_id"])
        self.assertEqual(x["B000"]["as_of_at"],"2026-01-01T23:59:59+00:00")

    def test_detection_remains_blocked_for_same_id(self):
        b,x=convert(self.root)
        ref=x["B000"]; pid=ref["patient_id"]
        result=DetectionService().assess(dict(interface_version="detection-integration-v1",
             request_id="test",patient_id=pid,as_of_at=ref["as_of_at"],trigger="manual",
             patient_bundle=synthetic_patient_bundle(b,pid)))
        self.assertFalse(result["prediction_dispatch_allowed"])
        self.assertNotEqual(result["assessment"]["prediction_eligibility"]["status"],"eligible")
        s=reconcile_scores(self.scores,x)
        self.assertEqual(s["B000"]["research_risk_12m"],.1)
        self.assertFalse(s["B000"]["clinical_dispatch_authorized"])

    def test_manifest_rejects_changes(self):
        with (self.root/SOURCE_PATHS[1]).open("a") as f:f.write("\n")
        with self.assertRaisesRegex(ValueError,"hash mismatch"):convert(self.root)

    def test_score_scope_and_withheld(self):
        _,x=convert(self.root)
        rows=read_csv(self.scores)
        rows[0]["risk_12m"]="";rows[0]["eligibility"]="data_review"
        write_csv(self.scores,rows)
        self.assertIsNone(reconcile_scores(self.scores,x)["B000"]["research_risk_12m"])
        rows[0]["risk_12m"]="0"
        write_csv(self.scores,rows)
        with self.assertRaises(ValueError):reconcile_scores(self.scores,x)

    def test_reject_non_synthetic_score(self):
        _,x=convert(self.root)
        rows=read_csv(self.scores)
        rows[0]["synthetic_only"]="False"
        write_csv(self.scores,rows)
        with self.assertRaises(ValueError):reconcile_scores(self.scores,x)
