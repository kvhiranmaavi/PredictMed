"""Route predicate and final JSON-schema tests; not complete clinical acceptance."""
import copy
import json
import os
from pathlib import Path
import unittest

from agents.detection.data_loader import PatientDataLoader,read_json
from agents.detection.snapshot_builder import SnapshotBuilder
from agents.detection.screening import evaluate_screening,load_screening_policy
from agents.detection.testing_assessment import evaluate_testing,load_testing_policy
from agents.detection.monitoring import evaluate_monitoring,load_monitoring_policy
from agents.detection.clinical_review import evaluate_clinical_review,load_clinical_policy
from agents.detection.ml_eligibility import evaluate_ml_eligibility,load_ml_policy,EligibilityAdapter,EndpointTestEvidence
from agents.detection.routing import compose_routing,validate_detection_output

ROOT=Path(__file__).resolve().parents[2]
OVERRIDE=os.getenv("PREDICTMED_STAGE_A_DIR")
def path(filename,relative):return Path(OVERRIDE)/filename if OVERRIDE else ROOT/relative/filename
DATA=path("PredictMed_Functional_Input.json","data/functional")
SCHEMA=path("patient_dataset.schema.json","schemas")
MANIFEST=path("Scenario_Manifest.json","data/test_fixtures")
POLICY=path("Policy_Profiles.json","config")
ML_POLICY=path("ml_policy.json","config")
HARNESS=path("Test_Harness.json","data/test_fixtures")
OUTPUT_SCHEMA=path("detection_output.schema.json","schemas")
EXPECTED=path("Expected_Results.json","data/test_fixtures")
ASSESSMENTS=read_json(MANIFEST)["assessments"]
ORACLE={x["expected_output_ref"]:x for x in read_json(EXPECTED)["expected_results"]}
MOCK={r["expected_output_ref"]:r for r in read_json(HARNESS)["test_controls_only"] if r["kind"]=="ML_TEST_DOUBLE"}

class RoutingHarness:
    def __init__(self):
        self.builder=SnapshotBuilder(PatientDataLoader.from_json(DATA,SCHEMA))
        self.policy=load_ml_policy(ML_POLICY)
    def inputs(self,a,mock=True):
        s=self.builder.build(a["patient_id"],a["as_of_at"]);n=a["policy_profile"]
        sc=evaluate_screening(s,load_screening_policy(n,POLICY))
        # Mock clinical derivation/coarse profiles are already explicitly
        # opted into Stage A test execution, separate from ML mock functions.
        ts=evaluate_testing(s,sc,load_testing_policy(n,POLICY),synthetic_test_mode=mock)
        mp=load_monitoring_policy(n,POLICY)
        mon=evaluate_monitoring(s,sc,ts,mp)
        cl=evaluate_clinical_review(s,sc,ts,mon,load_clinical_policy(n,POLICY))
        c=MOCK.get(a["expected_output_ref"]) if mock else None
        kw={}
        if c:
            ep=EndpointTestEvidence(a["patient_id"],a["as_of_at"],c["prior_target_event"],c["target_definition_version"],c.get("prior_target_event_at"))
            ad=None
            if c.get("function_result"):
                v=c["eligibility_function_version"];reply=c["function_result"]
                ad=EligibilityAdapter(v,lambda p:{**reply,"request_hash":p["request_hash"],"eligibility_function_version":v},"MOCK-RSF-v1",True)
            kw={"synthetic_test_mode":True,"mock_endpoint":ep,"adapter":ad}
        ml=evaluate_ml_eligibility(s,sc,mon,cl,self.policy,**kw)
        return (s,sc,ts,mon,cl,ml),{"schema_path":OUTPUT_SCHEMA,"synthetic_test_mode":bool(c),"approach_days":mp.approach_days}
    def evaluate(self,a,mock=True):
        args,kw=self.inputs(a,mock);return compose_routing(*args,**kw)


def compare_one(a,output):
    expected=ORACLE[a["expected_output_ref"]]
    actual=set(output["routes"]);required=set(expected["required_routes"]);forbidden=set(expected["forbidden_routes"])
    ca=output["clinical_assessment"]
    cats={k:{"expected":v,"actual":ca[k]} for k,v in expected["category_assertions"].items() if v is not None and ca[k]!=v}
    rules=set(f["rule_id"] for f in ca["findings"])
    actual_status=output["prediction_eligibility"]["status"]
    return {"expected_output_ref":a["expected_output_ref"],"required_routes":sorted(required),"actual_routes":sorted(actual),
            "missing_routes":sorted(required-actual),"forbidden_routes_present":sorted(forbidden&actual),
            "unexpected_exact_routes":sorted(actual-required) if expected["exact_route_union"] else [],
            "exact_route_union_required":expected["exact_route_union"],
            "expected_ml_status":expected["ml_disposition"]["status"],"actual_ml_status":actual_status,
            "category_mismatches":cats,"expected_rule_ids_missing":sorted(set(expected["rule_ids"])-rules),
            "schema_limitations":expected["schema_limitations"]}


class RoutingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.harness=RoutingHarness()
    def cases(self,t):return [a for a in ASSESSMENTS if a["test_id"]==t]
    def results(self,t,**kwargs):return [self.harness.evaluate(a,**kwargs) for a in self.cases(t)]

    def test_no_action_exclusive(self):
        r=self.results("T001")[0];self.assertEqual(r["routes"],["NO_ACTION_REQUIRED"]);self.assertFalse(r["human_review_required"])

    def test_baseline_pair_gap(self):
        r=self.results("T003")[0];self.assertTrue({"SCREENING_REVIEW","TESTING_GAP_REVIEW"}<=set(r["routes"]))

    def test_missing_age_still_evidence_gap(self):
        for r in self.results("T060"):self.assertTrue({"DATA_QUALITY_REVIEW","TESTING_GAP_REVIEW"}<=set(r["routes"]))

    def test_scheduled_overdue_keeps_both(self):
        r=self.results("T024")[0];self.assertTrue({"OVERDUE_TEST_REVIEW","PENDING_TEST_FOLLOWUP","TESTING_GAP_REVIEW"}<=set(r["routes"]))

    def test_acute_review_independent(self):
        for r in self.results("T052")+self.results("T088"):
            self.assertTrue({"CLINICAL_REVIEW","ALTERNATIVE_CARE_PATHWAY"}<=set(r["routes"]))
            self.assertNotIn("ML_PREDICTION",r["routes"])

    def test_mock_ml_gap_coexist(self):
        a=self.results("T081")[0];self.assertTrue({"ML_PREDICTION","TESTING_GAP_REVIEW"}<=set(a["routes"]))
        b=self.results("T081",mock=False)[0];self.assertNotIn("ML_PREDICTION",b["routes"])
        self.assertTrue(any(f["status"]=="MOCK_ELIGIBLE_ROUTE_TEST" for f in a["clinical_assessment"]["findings"]))

    def test_mock_cannot_be_routed_ordinary(self):
        args,kw=self.harness.inputs(self.cases("T081")[0])
        kw["synthetic_test_mode"]=False
        with self.assertRaises(ValueError):compose_routing(*args,**kw)

    def test_inactive_handover_not_new_routine(self):
        for r in self.results("T075"):
            self.assertIn("ALTERNATIVE_CARE_PATHWAY",r["routes"])
            self.assertFalse({"ML_PREDICTION","SCREENING_REVIEW","TESTING_GAP_REVIEW","OVERDUE_TEST_REVIEW","PENDING_TEST_FOLLOWUP"}&set(r["routes"]))
            self.assertIsNone(r["next_reassessment_at"])

    def test_pending_not_no_action(self):
        r=self.results("T082")[0];self.assertNotIn("NO_ACTION_REQUIRED",r["routes"]);self.assertNotIn("ML_PREDICTION",r["routes"])

    def test_due_timer_transitions(self):
        r=self.results("T020")
        self.assertEqual(r[0]["next_reassessment_at"],"2026-12-22T00:00:00+05:30")
        self.assertEqual(r[1]["next_reassessment_at"],"2026-12-23T00:00:00+05:30")
        self.assertIn("OVERDUE_TEST_REVIEW",r[2]["routes"])

    def test_order_completion_resolves_pending(self):
        a,b,c=self.results("T086");self.assertNotIn("PENDING_TEST_FOLLOWUP",a["routes"])
        self.assertIn("PENDING_TEST_FOLLOWUP",b["routes"]);self.assertNotIn("PENDING_TEST_FOLLOWUP",c["routes"])

    def test_repeatable_id_and_no_audit_hash(self):
        args,kw=self.harness.inputs(self.cases("T069")[0]);prior=copy.deepcopy(args)
        a=compose_routing(*args,**kw);self.assertEqual(args,prior)
        args[0]["audit"]={"excluded_event_reasons":{"fiction":"not_yet_visible"}}
        b=compose_routing(*args,**kw);self.assertEqual(a,b)

    def test_finding_identity_across_ticks(self):
        a,b=self.results("T069")
        def ids(r):return {f["status"]:f["finding_id"] for f in r["clinical_assessment"]["findings"] if f["rule_id"]=="DET-ML-001"}
        common=set(ids(a))&set(ids(b));self.assertTrue(common)
        for k in common:self.assertEqual(ids(a)[k],ids(b)[k])

    def test_mismatched_snapshot_rejected(self):
        args,kw=self.harness.inputs(self.cases("T003")[0]);args[2]["patient_id"]="different"
        with self.assertRaises(ValueError):compose_routing(*args,**kw)

    def test_no_forged_prediction_status(self):
        args,kw=self.harness.inputs(self.cases("T003")[0]);args[-1]["prediction_eligibility"]["status"]="eligible"
        r=compose_routing(*args,**kw);self.assertNotIn("ML_PREDICTION",r["routes"]);self.assertEqual(r["prediction_eligibility"]["status"],"pending")


def checkpoint(a):
    def test(self):
        args,kw=self.harness.inputs(a)
        r=compose_routing(*args,**kw);validate_detection_output(r,OUTPUT_SCHEMA)
        row=compare_one(a,r)
        self.assertFalse(row["missing_routes"],row)
        self.assertFalse(row["forbidden_routes_present"],row)
        self.assertFalse(row["unexpected_exact_routes"],row)
        self.assertTrue("NO_ACTION_REQUIRED" not in r["routes"] or r["routes"]==["NO_ACTION_REQUIRED"])
        self.assertEqual(r["human_review_required"],r["routes"]!=["NO_ACTION_REQUIRED"])
        if not kw["synthetic_test_mode"]:self.assertNotIn("ML_PREDICTION",r["routes"])
        visible=set(args[0]["selected_events"])|set(args[0]["review_events"])
        self.assertTrue(all(set(f["evidence_refs"])<=visible for f in r["clinical_assessment"]["findings"]))
    return test

for a in ASSESSMENTS:
    setattr(RoutingTests,"test_checkpoint_"+a["expected_output_ref"].replace("-","_"),checkpoint(a))

def comparison_report():
    h=RoutingHarness();rows=[compare_one(a,h.evaluate(a)) for a in ASSESSMENTS]
    summary={"checkpoints":len(rows),"route_predicates_pass":sum(not (r["missing_routes"] or r["forbidden_routes_present"] or r["unexpected_exact_routes"]) for r in rows),
             "exact_route_union_asserted":sum(r["exact_route_union_required"] for r in rows),
             "ml_status_exact_match":sum(r["actual_ml_status"]==r["expected_ml_status"] for r in rows),
             "category_assertions_pass":sum(not r["category_mismatches"] for r in rows),
             "all_catalog_rule_ids_present":sum(not r["expected_rule_ids_missing"] for r in rows),
             "schema_limited_checkpoints":sum(bool(r["schema_limitations"]) for r in rows)}
    return {"summary":summary,"notes":"Separate exploratory comparisons, not full acceptance. Route checks are required/forbidden predicates, exact only where requested. Non-null category assertions checked. Catalog rule IDs may include rules not triggered; compare manually. ML mismatches remain provisional and require reconciliation; mock fixtures explicitly injected. Clinical text/lifecycle/other assertions not evaluated here.","checkpoints":rows}

if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser();parser.add_argument("--comparison-json",required=True);args=parser.parse_args()
    report=comparison_report();p=Path(args.comparison_json);p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(report,indent=2)+"\n")
    print(json.dumps(report["summary"],indent=2))
