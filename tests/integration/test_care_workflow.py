"""Administrative workflow tests; fixture edits exercise interface behavior only."""
import unittest
from copy import deepcopy
from agents.care_workflow import plan, record_review, link_reassessment

DATE = "2026-12-22T23:59:00+05:30"
LATER = "2026-12-24T12:00:00+05:30"
REVIEW = "2026-12-23T12:00:00+05:30"


def batch(specs, date=DATE):
    rows, queue = [], []
    for pid, urgent, routes in specs:
        aid = "A-" + pid + "-" + date
        e = {"valid_egfr_measurements": 2, "status": "insufficient_history",
             "reason_codes": ["INSUFFICIENT_DISTINCT_HISTORY"]}
        c = dict(ckd_status="UNKNOWN", chronicity_status="unknown", gfr_category="unknown",
                 albuminuria_category="unknown", acute_review_status="urgent_review" if urgent else "unknown",
                 findings=[{"finding_id": "F-" + pid, "evidence_refs": ["E-" + pid]}])
        a = dict(patient_id=pid, assessment_id=aid, as_of_at=date, clinical_assessment=c,
                 prediction_eligibility=e, routes=routes or ["NO_ACTION_REQUIRED"])
        proposals = [dict(patient_id=pid, assessment_id=aid, route=r, description="Review",
                          status="awaiting_human_review", executed=False) for r in routes]
        rows.append(dict(research_only=True, patient_id=pid, as_of_at=date,
                         detection=dict(assessment=a, prediction_dispatch_allowed=False),
                         prediction=dict(status="blocked", risk_12m=None, dispatch_allowed=False,
                                         eligibility_status=e["status"], reasons=e["reason_codes"]),
                         follow_up_proposals=proposals))
        if routes:
            queue.append(dict(patient_id=pid, assessment_id=aid, urgent_flag_from_detection=urgent,
                              routes=routes, approval_status="awaiting_human_review"))
    queue.sort(key=lambda x: (not x["urgent_flag_from_detection"], x["patient_id"]))
    return dict(research_only=True, assessment_count=len(rows), prediction_count=0,
                review_queue_count=len(queue), review_queue=queue, assessment_results=rows)


class CareWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.batch = batch([("SYN-A", False, ["DATA_QUALITY_REVIEW"]),
                            ("SYN-B", True, ["CLINICAL_REVIEW"]),
                            ("SYN-C", True, ["CLINICAL_REVIEW"]),
                            ("SYN-D", False, [])])

    def test_capacity_urgent_overflow_and_no_loss(self):
        out = plan(self.batch, 15, 15)
        self.assertEqual([t["patient_id"] for t in out["tasks"]], ["SYN-B", "SYN-C", "SYN-A"])
        self.assertEqual(out["allocation_counts"], {"planned": 1, "urgent_capacity_overflow": 1,
                                                    "deferred_capacity": 1})
        self.assertEqual(out["assessment_count"], 4)
        self.assertEqual(out["tasks"][0]["findings"][0]["evidence_refs"], ["E-SYN-B"])
        self.assertEqual(out["prediction_count"], 0)

    def test_zero_capacity(self):
        out = plan(self.batch, 0, 15)
        self.assertEqual(out["available_slots"], 0)
        self.assertEqual(out["allocation_counts"]["urgent_capacity_overflow"], 2)

    def test_invalid_capacity(self):
        for cap, duration in [(-1, 15), (10, 0), (True, 1), (10, 1.5)]:
            with self.assertRaises(ValueError):
                plan(self.batch, cap, duration)

    def test_reject_gate_change(self):
        for path, val in [("dispatch_allowed", True), ("risk_12m", 0.1), ("status", "eligible")]:
            b = deepcopy(self.batch)
            b["assessment_results"][0]["prediction"][path] = val
            with self.assertRaises(ValueError):
                plan(b, 15, 15)

    def test_reject_duplicate_and_queue_mismatch(self):
        b = deepcopy(self.batch)
        b["assessment_results"][1] = b["assessment_results"][0]
        with self.assertRaises(ValueError):
            plan(b, 15, 15)
        b = deepcopy(self.batch)
        b["review_queue"].pop()
        with self.assertRaises(ValueError):
            plan(b, 15, 15)

    def test_reject_proposal_execution_and_nonresearch(self):
        b = deepcopy(self.batch)
        b["assessment_results"][0]["follow_up_proposals"][0]["executed"] = True
        with self.assertRaises(ValueError):
            plan(b, 15, 15)
        b = deepcopy(self.batch)
        b["research_only"] = False
        with self.assertRaises(ValueError):
            plan(b, 15, 15)

    def test_review_keeps_execution_blocked(self):
        original = plan(self.batch, 15, 15)
        out = record_review(original, "SYN-B", "approve_tracking", "SYN-DEMO", REVIEW, "Demo only")
        self.assertEqual(original["tasks"][0]["review_state"], "awaiting_human_review")
        self.assertEqual(out["tasks"][0]["review_state"], "approved_for_review_tracking")
        self.assertFalse(out["execution_authorized"])
        self.assertFalse(out["tasks"][0]["executed"])

    def test_invalid_review(self):
        original = plan(self.batch, 15, 15)
        for pid, reviewer, date, note in [("SYN-X", "SYN-DEMO", REVIEW, "x"),
                                         ("SYN-B", "REAL", REVIEW, "x"),
                                         ("SYN-B", "SYN-DEMO", "2020-01-01T00:00:00Z", "x"),
                                         ("SYN-B", "SYN-DEMO", REVIEW, " ")]:
            with self.assertRaises(ValueError):
                record_review(original, pid, "approve_tracking", reviewer, date, note)

    def test_reassessment_does_not_close_or_carry_approval(self):
        out = record_review(plan(self.batch, 15, 15), "SYN-B", "approve_tracking",
                            "SYN-DEMO", REVIEW, "Demo")
        result = link_reassessment(out, batch([("SYN-B", False, [])], LATER), "SYN-B")
        task = result["tasks"][0]
        event = task["reassessment_history"][0]
        self.assertEqual(event["routes_not_observed_review"], ["CLINICAL_REVIEW"])
        self.assertFalse(event["automatically_closed"])
        self.assertEqual(task["review_state"], "awaiting_human_review")
        self.assertEqual(len(task["review_history"]), 1)
        self.assertTrue(result["replanning_required"])
        with self.assertRaises(ValueError):
            link_reassessment(result, batch([("SYN-B", False, [])], LATER), "SYN-B")

    def test_reassessment_new_routes_require_new_review(self):
        out = plan(self.batch, 15, 15)
        result = link_reassessment(out, batch([("SYN-B", True, ["CLINICAL_REVIEW", "TESTING_GAP_REVIEW"])],
                                              LATER), "SYN-B")
        event = result["tasks"][0]["reassessment_history"][0]
        self.assertEqual(event["new_routes"], ["TESTING_GAP_REVIEW"])
        self.assertEqual(event["persisting_routes"], ["CLINICAL_REVIEW"])
        self.assertTrue(event["urgent_flag_from_detection"])


if __name__ == "__main__":
    unittest.main()
