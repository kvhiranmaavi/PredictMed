import copy
import unittest

from agents.detection_handoff import convert_case, model_input_availability, handoff_rows, HANDOFF_FIELDS
from agents.detection.routing import ACTIONS
from agents.detection.integration import DetectionService
from collections import defaultdict


def fixture():
    d=defaultdict(list)
    d["patients"]=[dict(member_key="S0001",is_synthetic="1",birth_date="1980-01-01",
                         sex="F",prediction_date="2026-01-01")]
    for i,when in enumerate(("2025-01-01","2025-07-01","2026-01-01")):
        d["laboratory_results"].append(dict(member_key="S0001",is_synthetic="1",
            record_id="R"+str(i),test_code="eGFR",result_value="45",result_unit="mL/min/1.73m2",
            reported_equation="JSN2009",specimen_id="S"+str(i),lab_id="L",
            collected_at=when,available_at=when,result_status="final",assay="",specimen_type="derived"))
    return d


class TestHandoff(unittest.TestCase):
    def test_equation_and_readiness_separate(self):
        d=fixture()
        bundle,evidence,refs=convert_case("S0001",d)
        self.assertEqual({x["egfr_equation"] for x in bundle["tables"]["lab_observations"]},{"JSN2009"})
        m=model_input_availability(d["patients"][0],evidence)
        self.assertEqual(m["status"],"anchor_inputs_present")
        self.assertFalse(m["clinical_dispatch_authorized"])
        self.assertTrue(m["layer1_validation_required"])
        self.assertEqual(m["baseline_feature_readiness"],"not_evaluated")

    def test_wrong_equation_and_creatinine(self):
        d=fixture()
        d["laboratory_results"][-1]["reported_equation"]="CKD_EPI_2021"
        _,evidence,_=convert_case("S0001",d)
        self.assertEqual(model_input_availability(d["patients"][0],evidence)["status"],"anchor_inputs_missing")
        cr=dict(d["laboratory_results"][-1],record_id="Cr",test_code="Cr",result_value="1.5",
                result_unit="mg/dL",reported_equation="",assay="IDMS_simulated",specimen_type="serum")
        d["laboratory_results"].append(cr)
        _,evidence,_=convert_case("S0001",d)
        self.assertEqual(model_input_availability(d["patients"][0],evidence)["status"],"anchor_inputs_present")

    def test_future_data_no_leakage(self):
        d=fixture()
        baseline=convert_case("S0001",d)
        d["laboratory_results"].append(dict(d["laboratory_results"][0],record_id="future",available_at="2026-01-02"))
        self.assertEqual(baseline,convert_case("S0001",d))

    def test_conflicting_duplicate_preserved(self):
        d=fixture()
        d["laboratory_results"].append(dict(d["laboratory_results"][0],result_value="80"))
        b,e,r=convert_case("S0001",d)
        self.assertEqual(len(b["tables"]["lab_observations"]),4)
        self.assertEqual(len(r),4)

    def test_completion_and_decision_future_masked(self):
        d=fixture()
        d["lab_orders"]=[dict(order_id="O1",test_code="UACR",ordered_at="2025-12-01",
          due_at="2025-12-25",completed_at="2026-01-02",result_available_at="2026-01-03",result_mg_g="300")]
        d["care_plans"]=[dict(plan_id="P1",recommended_at="2025-12-01",decision_at="2026-01-02",
                             decision="approved",modified_action="future")]
        b,e,r=convert_case("S0001",d)
        self.assertEqual(b["tables"]["test_orders"][0]["status"],"active")
        self.assertEqual(e["lab_orders"][0]["result_mg_g"],"")
        self.assertEqual(e["care_plans"][0]["decision"],"")
        self.assertEqual(b["tables"]["care_plans"],[])

    def test_historical_context_not_negative(self):
        d=fixture()
        d["clinical_events"]=[dict(event_type="dialysis",event_date="2025-12-01",available_at="2025-12-01")]
        b,e,r=convert_case("S0001",d)
        m=model_input_availability(d["patients"][0],e)
        self.assertEqual(m["status"],"context_review_required")
        self.assertEqual(m["recorded_context_flags"],["dialysis"])
        self.assertEqual(b["tables"]["clinical_contexts"][0]["dialysis_status"],"unknown")

    def test_service_and_handoff_schema(self):
        b,_,refs=convert_case("S0001",fixture())
        result=DetectionService().assess(dict(interface_version="detection-integration-v1",
            request_id="handoff-1",patient_id="SYN-WORKFLOW-S0001",as_of_at="2026-01-01T23:59:59+00:00",
            trigger="manual",patient_bundle=b))
        self.assertFalse(result["prediction_dispatch_allowed"])
        rows=handoff_rows("S0001","2026-01-01",result["assessment"])
        self.assertTrue(rows)
        import json
        for r in rows:
            self.assertEqual(tuple(r),HANDOFF_FIELDS)
            self.assertEqual(r["status"],"review_required")
            self.assertTrue(set(json.loads(r["evidence_refs"]))<=set(refs))
            self.assertNotEqual(r["gap_type"],"ML_PREDICTION")
