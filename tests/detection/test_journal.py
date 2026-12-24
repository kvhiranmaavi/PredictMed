"""Storage-independent journal regressions (synthetic workflow fixtures only)."""
import copy
import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from test_workflow import invoke
from test_routing import ASSESSMENTS, DATA, SCHEMA, POLICY, ML_POLICY, OUTPUT_SCHEMA
from agents.detection.data_loader import PatientDataLoader
from agents.detection.workflow import DetectionWorkflow
from agents.detection.assessment_journal import AssessmentJournal


class JournalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        wf = DetectionWorkflow(PatientDataLoader.from_json(DATA, SCHEMA),
                               policy_path=POLICY, ml_path=ML_POLICY,
                               output_schema=OUTPUT_SCHEMA)
        cls.result = invoke(wf, next(a for a in ASSESSMENTS if a["test_id"] == "T003"), False)
        assert cls.result["clinical_assessment"]["findings"]

    def setUp(self):
        self.journal = AssessmentJournal(output_schema=OUTPUT_SCHEMA)
        self.r = copy.deepcopy(self.result)

    def later(self, n=1):
        r = copy.deepcopy(self.r)
        r["assessment_id"] += "-later-" + str(n)
        r["as_of_at"] = (datetime.fromisoformat(r["as_of_at"]) + timedelta(days=n)).isoformat()
        return r

    def transitions(self, r):
        return {x["finding_id"]: x["transition"] for x in self.journal.record(r)["transitions"]}

    def test_no_database_files(self):
        import os
        with TemporaryDirectory() as d:
            before = os.getcwd()
            try:
                os.chdir(d)
                self.journal.record(self.r)
                self.journal.snapshot()
                self.assertEqual(list(Path(d).iterdir()), [])
            finally:
                os.chdir(before)

    def test_non_synthetic_rejected(self):
        self.r["patient_id"] = "REAL-123"
        with self.assertRaisesRegex(ValueError, "synthetic"):
            self.journal.record(self.r)
        self.assertEqual(self.journal.snapshot()["assessments"], [])

    def test_snapshot_and_input_mutation_isolated(self):
        self.journal.record(self.r)
        original = self.journal.snapshot()
        self.r["clinical_assessment"]["findings"].clear()
        detached = self.journal.snapshot()
        detached["assessments"][0]["payload"].clear()
        detached["findings"][0]["payload"].clear()
        self.assertEqual(self.journal.snapshot(), original)
        json.dumps(original, allow_nan=False)

    def test_lifecycle_observed_changed_absent_reobserved(self):
        fid = self.r["clinical_assessment"]["findings"][0]["finding_id"]
        self.assertEqual(self.transitions(self.r)[fid], "observed")
        changed = self.later()
        changed["clinical_assessment"]["findings"][0]["recommended_action"] += " Synthetic test."
        self.assertEqual(self.transitions(changed)[fid], "evidence_changed")
        absent = self.later(2)
        absent["clinical_assessment"]["findings"] = [
            f for f in absent["clinical_assessment"]["findings"] if f["finding_id"] != fid]
        self.assertEqual(self.transitions(absent)[fid], "not_observed_review")
        self.assertEqual(self.transitions(self.later(3))[fid], "reobserved")
        snapshot = self.journal.snapshot()
        self.assertEqual(len(snapshot["assessments"]), 4)
        self.assertEqual([x["transition"] for x in snapshot["transitions"] if x["finding_id"] == fid],
                         ["observed", "evidence_changed", "not_observed_review", "reobserved"])

    def test_handover_transition(self):
        self.journal.record(self.r)
        later = self.later()
        later["clinical_assessment"]["findings"] = []
        later["prediction_eligibility"]["reason_codes"].append("CARE_INACTIVE")
        self.assertEqual(set(self.transitions(later).values()), {"handover_review"})
        self.assertEqual({f["state"] for f in self.journal.snapshot()["findings"]}, {"handover_review"})

    def test_duplicate_finding_rolls_back(self):
        self.journal.record(self.r)
        before = self.journal.snapshot()
        later = self.later()
        later["clinical_assessment"]["findings"].append(
            copy.deepcopy(later["clinical_assessment"]["findings"][0]))
        with self.assertRaises(ValueError):
            self.journal.record(later)
        self.assertEqual(self.journal.snapshot(), before)

    def test_patient_profile_isolation(self):
        self.journal.record(self.r)
        alternate = copy.deepcopy(self.r)
        alternate["assessment_id"] += "-other"
        alternate["policy_profile"] += "-other"
        self.assertEqual(self.journal.record(alternate)["disposition"], "current")
        self.assertEqual(len(self.journal.snapshot()["current"]), 2)

    def test_concurrent_exact_replay(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            dispositions = list(pool.map(lambda _: self.journal.record(self.r)["disposition"], range(8)))
        self.assertEqual(dispositions.count("current"), 1)
        self.assertEqual(dispositions.count("replay"), 7)
        self.assertEqual(len(self.journal.snapshot()["assessments"]), 1)

    def test_identical_utc_cutoff_conflict(self):
        self.journal.record(self.r)
        alternate = copy.deepcopy(self.r)
        alternate["assessment_id"] += "-utc"
        from datetime import timezone
        alternate["as_of_at"] = datetime.fromisoformat(alternate["as_of_at"]).astimezone(timezone.utc).isoformat()
        self.assertEqual(self.journal.record(alternate)["disposition"], "same_cutoff_conflict")
        self.assertEqual(self.journal.snapshot()["current"][0]["assessment_id"], self.r["assessment_id"])
