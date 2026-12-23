import copy
import csv
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import test_linked_replay
from agents.automatic_dispatch import select_decision, parse_overrides, run
from agents.linked_replay import digest,read_csv


class TestAutomaticDispatch(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.fixture=test_linked_replay.LinkedReplayTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.dataset=self.fixture.root
        self.ml=self.root/"ml";self.ml.mkdir()
        self.models=self.root/"models";self.models.mkdir()
        (self.ml/"predict.py").write_text("# mock transport only")
        (self.models/"stub").write_text("stub")
        lock={"profile":"rsf-jsn2009-36-research-v1","dataset_manifest_sha256":digest(self.dataset/"manifest.json"),
              "source_files":{"predict.py":digest(self.ml/"predict.py")},
              "model_files":{"stub":digest(self.models/"stub")}}
        self.lock=self.root/"lock.json";self.lock.write_text(json.dumps(lock))
        self.patch=patch("agents.automatic_dispatch.LOCK",self.lock);self.patch.start();self.addCleanup(self.patch.stop)
        self.out=self.root/"out"
        self.good={"research_only":True,"prediction_dispatch_allowed":False,
                "assessment":{"patient_id":"SYN-REPLAY-B000","prediction_eligibility":{"status":"unresolved",
                 "reason_codes":["CKD_VERIFICATION_REQUIRED"]},"routes":["DATA_QUALITY_REVIEW"],
                 "clinical_assessment":{"acute_review_status":"not_established_in_available_records"}}}
        self.preflight={"eligibility":"schedule_ready","baseline_check":"passed"}

    def test_good_research_record(self):
        d=select_decision(self.good,self.preflight,"mapped_fixture_baseline")
        self.assertEqual(d["status"],"research_dispatch_ready")
        self.assertFalse(d["clinical_dispatch_authorized"])

    def test_detection_context_withholds(self):
        bad=copy.deepcopy(self.good);bad["assessment"]["routes"].append("CLINICAL_REVIEW")
        self.assertIn("DETECTION_REVIEW_REQUIRED",select_decision(bad,self.preflight,"mapped_fixture_baseline")["reason_codes"])

    def test_layer1_and_baseline_gates(self):
        for st in ("clinical_review","data_review","outside_scope","insufficient_or_irregular_schedule"):
            with self.subTest(st=st):
                self.assertEqual(select_decision(self.good,dict(self.preflight,eligibility=st),"mapped_fixture_baseline")["status"],"withheld")
        self.assertEqual(select_decision(self.good,self.preflight,"landmark_mismatch")["status"],"withheld")
        self.assertEqual(select_decision(self.good,dict(self.preflight,baseline_check="failed"),"mapped_fixture_baseline")["status"],"withheld")

    def test_overrides(self):
        self.assertEqual(parse_overrides(["B000=2025-07-01"]),{"B000":"2025-07-01"})
        with self.assertRaises(ValueError):parse_overrides(["B000=2025-07-01","B000=2025-01-01"])

    def call(self,overrides=None,reference=None):
        return run(self.dataset,self.ml,self.models,sys.executable,self.out,engine="python",confirm_research=True,
                   overrides=overrides,reference_scores=reference)

    def test_mixed_dispatch_transport(self):
        calls=[]
        def stub(cmd,**kw):
            calls.append(cmd)
            if cmd[1].endswith("layer1_research_preflight.py"):
                patients=read_csv(Path(cmd[2]));labs=read_csv(Path(cmd[3]));base=read_csv(Path(cmd[4]))
                self.assertFalse(any(r["member_key"] in ("B000","B001") for r in labs+base))
                rows=[dict(member_key=p["member_key"],as_of=p["prediction_date"],
                          eligibility="insufficient_or_irregular_schedule" if p["member_key"] in ("B000","B001") else "schedule_ready",
                          baseline_check="not_checked" if p["member_key"] in ("B000","B001") else "passed") for p in patients]
                test_linked_replay.write_csv(Path(cmd[5]),rows)
            else:
                for option in ("--patients","--labs","--baseline"):
                    self.assertEqual({r["member_key"] for r in read_csv(Path(cmd[cmd.index(option)+1]))},{f"B{i:03d}" for i in range(2,12)})
                output=Path(cmd[cmd.index("--output")+1]);output.mkdir()
                test_linked_replay.write_csv(output/"research_scores.csv",[r for r in read_csv(self.fixture.scores) if r["member_key"] not in ("B000","B001")])
                for name in ("timeline.csv","audit.csv"):(output/name).write_text("test-only\n")
            return subprocess.CompletedProcess(cmd,0,stdout="",stderr="")
        with patch("agents.automatic_dispatch.DetectionService") as svc,patch("agents.automatic_dispatch.subprocess.run",side_effect=stub):
            svc.return_value.assess.side_effect=lambda req:dict(self.good,assessment=dict(self.good["assessment"],patient_id=req["patient_id"]))
            s=self.call({"B000":"2025-07-01","B001":"2025-01-01"},self.fixture.scores)
        self.assertEqual(len(calls),2)
        self.assertEqual(s["automatically_selected"],10)
        self.assertEqual(s["withheld_before_model"],2)
        self.assertEqual(s["research_scored"],10)
        self.assertEqual(s["clinical_dispatches"],0)
        self.assertEqual(s["independent_replay_parity"]["status"],"matched")
        details=json.loads((self.out/"Automatic_Dispatch_Details.json").read_text())
        self.assertIsNone(details[0]["research_model"])
        self.assertIsNone(details[1]["research_model"])

    def test_all_withheld_no_scoring_invocation(self):
        def stub(cmd,**kw):
            self.assertTrue(cmd[1].endswith("layer1_research_preflight.py"))
            rows=[dict(member_key=p["member_key"],as_of=p["prediction_date"],eligibility="data_review",
                       baseline_check="not_checked") for p in read_csv(Path(cmd[2]))]
            test_linked_replay.write_csv(Path(cmd[5]),rows)
            return subprocess.CompletedProcess(cmd,0,stdout="",stderr="")
        with patch("agents.automatic_dispatch.DetectionService") as svc,patch("agents.automatic_dispatch.subprocess.run",side_effect=stub) as proc:
            svc.return_value.assess.side_effect=lambda req:dict(self.good,assessment=dict(self.good["assessment"],patient_id=req["patient_id"]))
            s=self.call()
            proc.assert_called_once()
        self.assertEqual(s["model_cli_invocations"],0)
        self.assertEqual(s["withheld_before_model"],12)
        self.assertFalse((self.out/"research_scores.csv").exists())

    def test_changed_source_blocks_before_preflight(self):
        (self.ml/"predict.py").write_text("changed")
        with patch("agents.automatic_dispatch.subprocess.run") as proc:
            with self.assertRaisesRegex(ValueError,"Unreviewed"):self.call()
            proc.assert_not_called()
        self.assertFalse(self.out.exists())

    def test_preflight_error_no_published_output(self):
        with patch("agents.automatic_dispatch.DetectionService") as svc,patch("agents.automatic_dispatch.subprocess.run",side_effect=subprocess.CalledProcessError(1,["mock"])):
            svc.return_value.assess.side_effect=lambda req:dict(self.good,assessment=dict(self.good["assessment"],patient_id=req["patient_id"]))
            with self.assertRaises(subprocess.CalledProcessError):self.call()
        self.assertFalse(self.out.exists())
