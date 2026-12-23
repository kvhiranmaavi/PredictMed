"""Synthetic-only administrative review planning; never authorizes clinical action."""
from collections import Counter
from copy import deepcopy
from datetime import datetime
import re

PATIENT = re.compile(r"(?:SYN-[A-Za-z0-9_-]+|PM-B-[0-9]{4})")
DECISIONS = {"approve_tracking", "reject", "request_revision"}


def timestamp(value):
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.utcoffset() is None:
        raise ValueError("Timestamp must include an offset")
    return result


def require(condition, message):
    if not condition:
        raise ValueError(message)


def plan(batch, capacity_minutes, minutes_per_review):
    require(type(capacity_minutes) is int and capacity_minutes >= 0,
            "Capacity must be a nonnegative integer")
    require(type(minutes_per_review) is int and minutes_per_review > 0,
            "Review duration must be a positive integer")
    rows = batch["assessment_results"]
    require(batch["research_only"] is True and batch["prediction_count"] == 0
            and batch["assessment_count"] == len(rows), "Blocked research batch required")
    tasks, seen, assessments, queue = [], set(), set(), []
    history, eligibility, reasons = Counter(), Counter(), Counter()
    for row in rows:
        a = row["detection"]["assessment"]
        c, p = a["clinical_assessment"], row["prediction"]
        pid, aid = a["patient_id"], a["assessment_id"]
        require(row["research_only"] is True and PATIENT.fullmatch(pid) and pid not in seen
                and aid not in assessments and pid == row["patient_id"]
                and row["as_of_at"] == a["as_of_at"], "Invalid or duplicate assessment")
        seen.add(pid)
        assessments.add(aid)
        timestamp(a["as_of_at"])
        require(p["dispatch_allowed"] is False and p["risk_12m"] is None
                and p["status"] == "blocked"
                and row["detection"]["prediction_dispatch_allowed"] is False
                and a["prediction_eligibility"]["status"] != "eligible"
                and "ML_PREDICTION" not in a["routes"], "Prediction authorization not supported")
        e = a["prediction_eligibility"]
        require(p["eligibility_status"] == e["status"] and p["reasons"] == e["reason_codes"],
                "Prediction status mismatch")
        history[e["valid_egfr_measurements"]] += 1
        eligibility[e["status"]] += 1
        reasons.update(e["reason_codes"])
        proposals = row["follow_up_proposals"]
        routes = [r for r in a["routes"] if r != "NO_ACTION_REQUIRED"]
        require([x["route"] for x in proposals] == routes
                and len(routes) == len(set(routes)), "Route/proposal mismatch")
        for x in proposals:
            require(x["patient_id"] == pid and x["assessment_id"] == aid
                    and x["status"] == "awaiting_human_review" and x["executed"] is False,
                    "Invalid follow-up proposal")
        urgent = c["acute_review_status"] == "urgent_review"
        require(not urgent or bool(routes), "Urgent assessment missing review route")
        if not routes:
            continue
        queue.append({"patient_id": pid, "assessment_id": aid,
                      "urgent_flag_from_detection": urgent, "routes": routes,
                      "approval_status": "awaiting_human_review"})
        tasks.append({"patient_id": pid, "assessment_id": aid, "as_of_at": a["as_of_at"],
                      "urgent_flag_from_detection": urgent, "routes": routes,
                      "summary": {k: c[k] for k in ("ckd_status", "chronicity_status",
                          "gfr_category", "albuminuria_category", "acute_review_status")},
                      "findings": deepcopy(c["findings"]),
                      "prediction_eligibility": deepcopy(e),
                      "proposals": deepcopy(proposals),
                      "review_state": "awaiting_human_review", "review_history": [],
                      "reassessment_history": [], "executed": False})
    order = lambda x: (not x["urgent_flag_from_detection"], x["patient_id"])
    queue.sort(key=order)
    require(len(queue) == batch["review_queue_count"]
            and queue == batch["review_queue"], "Source queue mismatch")
    tasks.sort(key=order)
    slots = capacity_minutes // minutes_per_review
    for i, task in enumerate(tasks):
        task["allocation"] = ("planned" if i < slots else
                              "urgent_capacity_overflow" if task["urgent_flag_from_detection"]
                              else "deferred_capacity")
    counts = Counter(t["allocation"] for t in tasks)
    return {"research_only": True, "workflow_version": "care-workflow-v1",
            "prediction_count": 0, "execution_authorized": False,
            "ordering": "Existing urgent flag first; otherwise patient ID (administrative only)",
            "capacity_minutes": capacity_minutes, "minutes_per_review": minutes_per_review,
            "available_slots": slots, "assessment_count": len(rows),
            "review_queue_count": len(tasks), "allocation_counts": dict(counts),
            "readiness": {"valid_egfr_measurements": dict(sorted(history.items())),
                          "eligibility": dict(eligibility), "reason_counts": dict(reasons)},
            "tasks": tasks}


def _task(workflow, pid):
    require(workflow["research_only"] is True and workflow["execution_authorized"] is False
            and workflow["workflow_version"] == "care-workflow-v1", "Invalid research workflow")
    matches = [x for x in workflow["tasks"] if x["patient_id"] == pid]
    require(len(matches) == 1, "Patient task not uniquely found")
    return matches[0]


def record_review(workflow, pid, decision, reviewer, reviewed_at, note):
    """Record a simulated human decision; approval means tracking only."""
    updated = deepcopy(workflow)
    task = _task(updated, pid)
    require(decision in DECISIONS, "Unsupported decision")
    require(re.fullmatch(r"SYN-[A-Za-z0-9_-]+", reviewer) and bool(note.strip()),
            "Synthetic reviewer ID and nonempty note required")
    previous = [task["as_of_at"]] + [e["reviewed_at"] for e in task["review_history"]]
    previous += [e["as_of_at"] for e in task["reassessment_history"]]
    require(timestamp(reviewed_at) >= max(map(timestamp, previous)), "Review predates latest event")
    latest_aid = (task["reassessment_history"][-1]["assessment_id"]
                  if task["reassessment_history"] else task["assessment_id"])
    task["review_history"].append({"decision": decision, "reviewer": reviewer,
                                   "reviewed_at": reviewed_at, "note": note,
                                   "assessment_id": latest_aid})
    task["review_state"] = {"approve_tracking": "approved_for_review_tracking",
                            "reject": "rejected", "request_revision": "needs_revision"}[decision]
    return updated


def link_reassessment(workflow, batch, pid):
    """Link a later synthetic assessment; do not close tasks or carry approval forward."""
    updated = deepcopy(workflow)
    task = _task(updated, pid)
    # Validate entire new research batch with the same guard, even if patient has no routes.
    plan(batch, 0, 1)
    matches = [r for r in batch["assessment_results"] if r["patient_id"] == pid]
    require(len(matches) == 1, "New assessment missing")
    a = matches[0]["detection"]["assessment"]
    previous = [task["as_of_at"]] + [e["as_of_at"] for e in task["reassessment_history"]]
    previous += [e["reviewed_at"] for e in task["review_history"]]
    require(timestamp(a["as_of_at"]) > max(map(timestamp, previous)), "Reassessment must be later")
    require(a["assessment_id"] not in [task["assessment_id"]] +
            [e["assessment_id"] for e in task["reassessment_history"]], "Repeated assessment")
    old = set(task["reassessment_history"][-1]["routes"] if task["reassessment_history"]
              else task["routes"])
    new = set(a["routes"]) - {"NO_ACTION_REQUIRED"}
    task["reassessment_history"].append({
        "assessment_id": a["assessment_id"], "as_of_at": a["as_of_at"],
        "routes": sorted(new), "persisting_routes": sorted(old & new),
        "new_routes": sorted(new - old), "routes_not_observed_review": sorted(old - new),
        "urgent_flag_from_detection": a["clinical_assessment"]["acute_review_status"] == "urgent_review",
        "findings": deepcopy(a["clinical_assessment"]["findings"]),
        "prediction_eligibility": deepcopy(a["prediction_eligibility"]),
        "review_state": "awaiting_human_review", "automatically_closed": False})
    task["review_state"] = "awaiting_human_review"
    updated["replanning_required"] = True
    return updated
