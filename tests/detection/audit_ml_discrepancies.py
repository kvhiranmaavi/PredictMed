"""Read-only Stage A discrepancy investigation using actual workflow node evidence.

The acceptance validator remains the scoring authority. This audit cannot grant
eligibility, modify clinical rules, or feed expectations into inference.
"""
from __future__ import annotations

import argparse
from collections import Counter
import csv
import json
from pathlib import Path

from agents.detection.data_loader import PatientDataLoader, read_json
from agents.detection.workflow import DetectionWorkflow
from validate_detection_acceptance import ROOT, mock_args, paths, unique


def trace(wf, case, kwargs):
    """Execute the same Python nodes as assess and retain intermediate outputs."""
    adapter = kwargs.get("adapter")
    endpoint = kwargs.get("mock_endpoint")
    state = dict(patient_id=case["patient_id"], as_of_at=case["as_of_at"],
                 profile=case["policy_profile"],
                 synthetic_test_mode=kwargs.get("synthetic_test_mode", False),
                 mock_mode=endpoint is not None or (adapter is not None and adapter.mock_only),
                 adapter=adapter, mock_endpoint=endpoint)
    for _, node in wf.nodes:
        state.update(node(state))
    result = wf.assess(case["patient_id"], case["as_of_at"], case["policy_profile"], **kwargs)
    if state["result"] != result:
        raise ValueError("Trace differs from public assessment")
    return state


def summarize(state):
    clinical = state["clinical"]
    screening = state["screening"]
    monitoring = state["monitoring"]
    ml = state["eligibility"]
    result = state["result"]
    return {
        "clinical": {
            "ckd_status": clinical["ckd_evidence_status"],
            "chronicity": clinical["chronicity_status"],
            "gfr_category": monitoring["G"], "albuminuria_category": monitoring["A"],
            "stable_routine_scope": monitoring["stable_routine_scope"],
            "adult_status": screening["adult_status"],
            "possible_aki": clinical["possible_aki"], "urgent_review": clinical["urgent_review"],
            "screening_review_reasons": screening["review_reasons"],
            "findings": clinical["findings"],
            "routes": result["routes"],
        },
        "data_readiness": {
            "history_status": ml["history_status"],
            "distinct_valid_dates": ml["prediction_eligibility"]["valid_egfr_measurements"],
            "required_points": ml["required_points"],
            "missing_relative_months": ml["missing_relative_months"],
            "ambiguous_relative_months": ml["ambiguous_relative_months"],
            "excluded_history": ml["excluded_history"],
            "visible_egfr": [
                {k: row.get(k) for k in ("event_id", "effective_at", "result_value", "raw_unit",
                                         "egfr_equation", "gfr_indexing", "specimen_id", "context_refs")}
                for row in state["snapshot"]["tables"]["lab_observations"] if row["code"] == "SYN:EGFR"
            ],
            "endpoint_status": ml["endpoint_status"],
            "endpoint_records": state["snapshot"]["tables"].get("ml_contexts", []),
            "feature_vector_readiness": "unverified_owner_mapping_required",
        },
        "ml_eligibility": {**ml["prediction_eligibility"],
                           "model_contract_ready": ml["model_contract_ready"],
                           "prediction_authorized": ml["prediction_authorized"],
                           "mock_prediction_route_allowed": ml["mock_prediction_route_allowed"],
                           "findings": ml["findings"]},
    }


def disposition(expected, observed):
    """Explain only evidence-supported discrepancy patterns; surface new ones."""
    clinical = observed["clinical"]
    data = observed["data_readiness"]
    ml = observed["ml_eligibility"]
    pair = (expected, ml["status"])
    reasons = set(ml["reason_codes"])
    if (pair == ("unresolved", "insufficient_history")
            and data["history_status"] == "insufficient_history"
            and data["missing_relative_months"] and data["endpoint_status"] == "unknown"
            and "PRIOR_TARGET_EVENT_UNKNOWN" in reasons):
        return "history_and_endpoint_precedence", "Owner must define precedence of missing required history versus unknown prior endpoint; both remain observable."
    if (pair in {("not_eligible", "safety_hold"), ("unresolved", "safety_hold")}
            and "CLINICAL_OR_SPECIAL_CONTEXT_HOLD" in reasons
            and (clinical["gfr_category"] == "G5" or clinical["possible_aki"] or clinical["urgent_review"]
                 or set(clinical["screening_review_reasons"]) & {"PREGNANCY_REVIEW", "DIALYSIS_REVIEW", "TRANSPLANT_REVIEW", "CONSERVATIVE_CARE_REVIEW", "ACUTE_CONTEXT_REVIEW"})):
        return "clinical_hold_precedence", "Clinical and model owners must agree whether a safety hold or another concurrent blocker takes precedence."
    if (pair == ("pending", "unresolved") and data["history_status"] == "candidate_history"
            and data["endpoint_status"] == "unknown" and not ml["model_contract_ready"]
            and "PRIOR_TARGET_EVENT_UNKNOWN" in reasons):
        return "endpoint_and_contract_precedence", "Owner must define pending contract versus unresolved prior endpoint precedence and the versioned endpoint evidence required."
    raise ValueError(f"Unclassified discrepancy {pair}; investigate before disposition")


def audit(acceptance, fixture_dir=None):
    p = paths(fixture_dir)
    cases = unique(read_json(p["manifest"])["assessments"], "expected_output_ref")
    expected = unique(read_json(p["expected"])["expected_results"], "expected_output_ref")
    mocks = unique([c for c in read_json(p["harness"])["test_controls_only"]
                    if c["kind"] == "ML_TEST_DOUBLE"], "expected_output_ref")
    records = unique(acceptance["checkpoints"], "ref")
    if set(records) != set(cases) or set(cases) != set(expected):
        raise ValueError("Acceptance coverage incomplete")
    wf = DetectionWorkflow(PatientDataLoader.from_json(p["input"], p["schema"]),
                           policy_path=p["policy"], ml_path=p["ml_policy"], output_schema=p["output_schema"])
    rows = []
    for ref, row in sorted(records.items()):
        if row["ml_actual"] == row["ml_expected"] and row["ordinary_status_match"]:
            continue
        case = cases[ref]
        oracle = expected[ref]["ml_disposition"]
        fixture = summarize(trace(wf, case, mock_args(case, mocks.get(ref))))
        ordinary = summarize(trace(wf, case, {}))
        if (row["ml_expected"] != oracle["status"] or row["ordinary_expected"] != oracle["without_mock_status"]
                or row["ml_actual"] != fixture["ml_eligibility"]["status"]
                or row["ordinary_actual"] != ordinary["ml_eligibility"]["status"]
                or row["actual_routes"] != fixture["clinical"]["routes"]):
            raise ValueError("Fresh trace does not match acceptance report: " + ref)
        if ordinary["ml_eligibility"]["prediction_authorized"] or "ML_PREDICTION" in ordinary["clinical"]["routes"]:
            raise ValueError("Unexpected authorization under provisional contract: " + ref)
        group, decision = disposition(oracle["status"], fixture)
        rows.append({"ref": ref, "patient_id": case["patient_id"], "as_of_at": case["as_of_at"],
                     "expected": oracle, "fixture": fixture, "ordinary": ordinary,
                     "classification": group, "owner_decision": decision,
                     "runtime_defect_verified": False})
    with (ROOT / "docs" / "fields.csv").open(newline="") as source:
        fields = list(csv.DictReader(source))
    if len(fields) != 37 or len({f["feature"] for f in fields}) != 37:
        raise ValueError("Model feature manifest changed; review source")
    return {"acceptance_engine": acceptance["engine"], "checkpoint_count": len(records),
            "discrepancy_count": len(rows), "classifications": dict(Counter(r["classification"] for r in rows)),
            "feature_manifest_from_training_docs": fields,
            "model_contract_status": "provisional", "rows": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--acceptance", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--fixture-dir", type=Path)
    args = parser.parse_args()
    result = audit(read_json(args.acceptance), args.fixture_dir)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({k: result[k] for k in ("checkpoint_count", "discrepancy_count", "classifications")}, indent=2))


if __name__ == "__main__":
    main()
