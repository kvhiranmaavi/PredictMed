import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import subprocess
import sys

from agents.research_dispatch import run, verified_copy, validate_replay_assessment
from agents.linked_replay import digest
import test_linked_replay


class TestResearchDispatch(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.fixture=test_linked_replay.LinkedReplayTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.dataset=self.fixture.root
        self.ml=self.root/"ml"; self.ml.mkdir()
        self.models=self.root/"models";self.models.mkdir()
        (self.ml/"predict.py").write_text("# test-only placeholder")
        (self.models/"stub").write_text("test-only stub")
        lock={"profile":"test-only","dataset_manifest_sha256":digest(self.dataset/"manifest.json"),
              "source_files":{"predict.py":digest(self.ml/"predict.py")},
              "model_files":{"stub":digest(self.models/"stub")}}
        self.lock=self.root/"lock.json";self.lock.write_text(json.dumps(lock))
        self.patcher=patch("agents.research_dispatch.LOCK",self.lock);self.patcher.start();self.addCleanup(self.patcher.stop)
        self.out=self.root/"results"
        self.result={"research_only":True,"prediction_dispatch_allowed":False,
           "assessment":{"patient_id":"SYN-REPLAY-B000","prediction_eligibility":{"status":"unresolved",
            "reason_codes":["CKD_VERIFICATION_REQUIRED"]},"routes":["DATA_QUALITY_REVIEW"],
            "clinical_assessment":{"acute_review_status":"not_established_in_available_records"}}}

    def call(self,confirm=True,reference=None):
        return run(self.dataset,self.ml,self.models,sys.executable,self.out,engine="python",confirm_research=confirm,reference_scores=reference)

    def test_confirmation_required(self):
        with patch("agents.research_dispatch.subprocess.run") as invoke:
            with self.assertRaises(ValueError):self.call(False)
            invoke.assert_not_called()
        self.assertFalse(self.out.exists())

    def test_artifact_mismatch_blocks(self):
        (self.models/"stub").write_text("changed")
        with patch("agents.research_dispatch.subprocess.run") as invoke:
            with self.assertRaisesRegex(ValueError,"Unreviewed"):self.call()
            invoke.assert_not_called()

    def test_replay_gate_safety_hold(self):
        a=copy.deepcopy(self.result);a["assessment"]["prediction_eligibility"]["status"]="safety_hold"
        with self.assertRaises(ValueError):validate_replay_assessment(a)
        a=copy.deepcopy(self.result);a["assessment"]["routes"].append("CLINICAL_REVIEW")
        with self.assertRaises(ValueError):validate_replay_assessment(a)

    def test_cli_failure_no_published_output(self):
        # This is an explicitly mocked process; no model is executed.
        with patch("agents.research_dispatch.DetectionService") as service,patch("agents.research_dispatch.subprocess.run",side_effect=subprocess.CalledProcessError(1,["fake"])):
            service.return_value.assess.side_effect=lambda r:dict(self.result,assessment=dict(self.result["assessment"],patient_id=r["patient_id"]))
            with self.assertRaises(subprocess.CalledProcessError):self.call()
        self.assertFalse(self.out.exists())

    def test_orchestration_process_contract(self):
        # Synthetic stub scores test the transport; they are NOT model results.
        def stub(command,**kw):
            self.assertIn("--synthetic",command)
            target=Path(command[command.index("--output")+1]);target.mkdir()
            (target/"research_scores.csv").write_bytes(self.fixture.scores.read_bytes())
            for name in ("timeline.csv","audit.csv"):(target/name).write_text("test_only\n")
            return subprocess.CompletedProcess(command,0,stdout="Mock only",stderr="")
        with patch("agents.research_dispatch.DetectionService") as service,patch("agents.research_dispatch.subprocess.run",side_effect=stub) as invoke:
            service.return_value.assess.side_effect=lambda r:dict(self.result,assessment=dict(self.result["assessment"],patient_id=r["patient_id"]))
            s=self.call(reference=self.fixture.scores)
            self.assertEqual(service.return_value.assess.call_count,12)
            invoke.assert_called_once()
        self.assertEqual(s["research_scored"],12)
        self.assertEqual(s["independent_replay_parity"]["status"],"matched")
        self.assertEqual(s["clinical_dispatches"],0)
        self.assertFalse(s["clinical_dispatch_authorized"])
        self.assertTrue((self.out/"Research_Dispatch_Details.json").exists())
