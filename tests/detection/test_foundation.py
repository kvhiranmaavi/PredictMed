"""Foundation checks against the Stage A fixtures, not clinical rule tests."""
import copy
import os
from pathlib import Path

import unittest

from agents.detection.data_loader import DatasetError, PatientDataLoader, PatientNotFound, read_json
from agents.detection.snapshot_builder import SnapshotBuilder, timestamp, known_effective
from zoneinfo import ZoneInfo

ROOT=Path(__file__).resolve().parents[2]
OVERRIDE=os.getenv("PREDICTMED_STAGE_A_DIR")
DATA=Path(OVERRIDE)/"PredictMed_Functional_Input.json" if OVERRIDE else ROOT/"data/functional/PredictMed_Functional_Input.json"
SCHEMA=Path(OVERRIDE)/"patient_dataset.schema.json" if OVERRIDE else ROOT/"schemas/patient_dataset.schema.json"
MANIFEST=Path(OVERRIDE)/"Scenario_Manifest.json" if OVERRIDE else ROOT/"data/test_fixtures/Scenario_Manifest.json"
ASSESSMENTS=read_json(MANIFEST)["assessments"]


def snapshots(builder,case):
    return [builder.build(a["patient_id"],a["as_of_at"]) for a in ASSESSMENTS if a["test_id"]==case]


def labs(snapshot,code=None,review=False):
    return [r for r in snapshot["review_tables" if review else "tables"]["lab_observations"] if code is None or r["code"]==code]


def values(snapshot,code):
    return [r["result_value"] for r in labs(snapshot,code)]


class FoundationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.loader=PatientDataLoader.from_json(DATA,SCHEMA)
        cls.builder=SnapshotBuilder(cls.loader)

    def test_inventory(self):
        loader=self.loader
        assert len(loader.patient_ids)==161
        assert loader.event_count==1777
        assert len(ASSESSMENTS)==177
        assert len({a["test_id"] for a in ASSESSMENTS})==90


    def test_copy_and_missing_patient(self):
        loader=self.loader
        pid=loader.patient_ids[0]
        modified=loader.records(pid)
        modified["events"].clear()
        assert loader.records(pid)["events"]
        with self.assertRaises(PatientNotFound): loader.patient("absent")


    def test_schema_error(self):
        with self.assertRaisesRegex(DatasetError,"Schema validation failed"):
            PatientDataLoader({},read_json(SCHEMA))


    def test_duplicate_patient_rejected(self):
        data=read_json(DATA)
        data["tables"]["patients"].append(copy.deepcopy(data["tables"]["patients"][0]))
        with self.assertRaisesRegex(DatasetError,"Duplicate patient"):
            PatientDataLoader(data,read_json(SCHEMA))

    def test_wrong_patient_event_rejected(self):
        data=read_json(DATA)
        row=data["tables"]["lab_observations"][0]
        row["patient_id"]=next(p["patient_id"] for p in data["tables"]["patients"] if p["patient_id"]!=row["patient_id"])
        with self.assertRaisesRegex(DatasetError,"Broken patient/event linkage"):
            PatientDataLoader(data,read_json(SCHEMA))

    def test_missing_event_payload_rejected(self):
        data=read_json(DATA)
        data["tables"]["lab_observations"].pop()
        with self.assertRaisesRegex(DatasetError,"Expected exactly one payload"):
            PatientDataLoader(data,read_json(SCHEMA))

    def test_missing_file(self):
        with self.assertRaises(DatasetError): read_json(DATA.parent/"not-a-patient-file.json")


    def test_timezone_required(self):
        with self.assertRaises(DatasetError): timestamp("2026-12-22T10:00:00")
        cutoff=timestamp("2026-12-21T19:00:00Z")
        assert known_effective("2026-12-22",cutoff,ZoneInfo("Asia/Kolkata"))
        assert not known_effective("2026-12-22",cutoff,ZoneInfo("UTC"))


    def test_correction(self):
        builder=self.builder
        a,b=snapshots(builder,"T067")
        assert values(a,"SYN:EGFR")==[48]
        assert values(b,"SYN:EGFR")==[78]
        assert "superseded" in b["audit"]["excluded_event_reasons"].values()


    def test_future_effective(self):
        builder=self.builder
        s=snapshots(builder,"T068")[0]
        assert not labs(s,"SYN:UACR")
        assert labs(s,"SYN:UACR",True)
        assert "FUTURE_EFFECTIVE_EVENT" in {f["code"] for f in s["findings"]}


    def test_delayed_result(self):
        builder=self.builder
        a,b=snapshots(builder,"T069")
        assert not labs(a,"SYN:UACR")
        assert not labs(a,"SYN:UACR",True)
        assert values(b,"SYN:UACR")==[10]


    def test_out_of_order_versions(self):
        builder=self.builder
        a,b=snapshots(builder,"T084")
        assert values(a,"SYN:EGFR")==values(b,"SYN:EGFR")==[78]


    def test_new_diagnosis(self):
        builder=self.builder
        a,b=snapshots(builder,"T085")
        assert "SYN:T2D" not in {r["code"] for r in a["tables"]["conditions"]}
        assert "SYN:T2D" in {r["code"] for r in b["tables"]["conditions"]}


    def test_order_lifecycle(self):
        builder=self.builder
        a,b,c=snapshots(builder,"T086")
        assert not a["tables"]["test_orders"]
        assert [r["status"] for r in b["tables"]["test_orders"]]==["active"]
        assert [r["status"] for r in c["tables"]["test_orders"]]==["completed"]
        assert values(c,"SYN:UACR")==[10]


    def test_preliminary_result_preserved(self):
        builder=self.builder
        s=snapshots(builder,"T088")[0]
        assert not labs(s,"SYN:EGFR")
        row=labs(s,"SYN:EGFR",True)[0]
        assert row["status"]=="preliminary" and row["result_value"]==18
        assert s["observation_states"][row["event_id"]]=="limited"


    def test_conflicting_results(self):
        builder=self.builder
        s=snapshots(builder,"T066")[0]
        assert not labs(s,"SYN:EGFR")
        assert {r["result_value"] for r in labs(s,"SYN:EGFR",True)}=={40,75}
        assert "CONFLICTING_SPECIMEN_RESULTS" in {f["code"] for f in s["findings"]}


    def test_invalid_fixtures(self):
        builder=self.builder
        cases=snapshots(builder,"T057")
        codes={f["code"] for s in cases for f in s["findings"]}
        assert {"NEGATIVE_VALUE","MISSING_OR_NONFINITE_VALUE","MISSING_OR_UNSUPPORTED_UNIT","INVALID_DERIVED_PAIR"}<=codes
        assert all(s["observation_states"][r["event_id"]]!="accepted" for s in cases for r in labs(s,review=True))


    def test_bounded_results(self):
        builder=self.builder
        bounded=[(s,r) for a in ASSESSMENTS for s in [builder.build(a["patient_id"],a["as_of_at"])] for r in labs(s,review=True) if r["comparator"] in {"ge","lt"}]
        assert bounded
        assert all(s["observation_states"][r["event_id"]]=="bounded" for s,r in bounded)


    def test_snapshot_repeatability(self):
        builder=self.builder
        a=ASSESSMENTS[0]
        first=builder.build(a["patient_id"],a["as_of_at"])
        expected=copy.deepcopy(first)
        first["patient"].clear()
        assert builder.build(a["patient_id"],a["as_of_at"])==expected

    def check_checkpoint(self,assessment):
        builder=self.builder
        s=builder.build(assessment["patient_id"],assessment["as_of_at"])
        cutoff=timestamp(s["as_of_at"])
        selected=set(s["selected_events"])
        review=set(s["review_events"])
        excluded=set(s["audit"]["excluded_event_reasons"])
        assert not(selected & review or selected & excluded or review & excluded)
        for eid,e in {**s["selected_events"],**s["review_events"]}.items():
            assert e["patient_id"]==s["patient_id"]
            assert timestamp(e["received_at"])<=cutoff
            assert timestamp(e["available_at"])<=cutoff
        for rows in s["tables"].values():
            for row in rows:
                eid=row["event_id"]
                assert eid in selected and row["patient_id"]==s["patient_id"]
                assert s["observation_states"].get(eid,"accepted")=="accepted"
                assert known_effective(s["selected_events"][eid]["effective_at"],cutoff,ZoneInfo(s["patient"]["care_timezone"]))
        for rows in s["review_tables"].values():
            for row in rows:
                assert row["event_id"] not in excluded

def checkpoint_test(assessment):
    def test(self):
        self.check_checkpoint(assessment)
    return test


for assessment in ASSESSMENTS:
    setattr(FoundationTests, "test_checkpoint_"+assessment["expected_output_ref"].replace("-","_"), checkpoint_test(assessment))


if __name__=="__main__":
    unittest.main()
