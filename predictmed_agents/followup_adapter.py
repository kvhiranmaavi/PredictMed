"""Pure adapters for trusted backend data. No persistence or authentication."""
from copy import deepcopy
from datetime import date
from .followup import number, time


def proposal(summary, queue, *, plan_id, decision_id, at):
    key = summary["member_key"]
    mode = summary["synthetic_only"]
    if type(mode) is not bool or queue["synthetic_only"] is not mode:
        raise ValueError("Mixed sources")
    if summary["as_of"] != queue["work_date"] or date.fromisoformat(summary["as_of"]) > time(at).date():
        raise ValueError("Incompatible snapshot")
    matches = [(bucket, item) for bucket in ("proposed", "overflow", "data_review", "unassigned")
               for item in queue[bucket] if item["member_key"] == key]
    if len(matches) != 1:
        raise ValueError("Expected one care decision")
    bucket, item = matches[0]
    if any(x["requires_nurse_approval"] is not True for x in (summary, queue, item)):
        raise ValueError("Review required")
    if any(item[k] != summary[k] for k in ("risk_12m", "route", "alerts")):
        raise ValueError("Care snapshot mismatch")
    if summary["risk_12m"] is not None and not 0 <= number(summary["risk_12m"]) <= 1:
        raise ValueError("Invalid probability")
    context = dict(summary=deepcopy(summary), allocation=bucket, care=deepcopy(item))
    return dict(id=plan_id, type="propose", at=at, patient=key,
                cohort="synthetic" if mode else "clinical", priority=item["route"],
                care_decision_id=decision_id, monitoring=[context])


def prediction_event(previous, current, *, plan_id, event_id):
    for field in ("patient", "cohort", "endpoint", "model_version", "horizon_months"):
        if not previous.get(field) or previous[field] != current[field]:
            raise ValueError("Incomparable " + field)
    if time(previous["at"]) >= time(current["at"]):
        raise ValueError("Expected later prediction")
    event = dict(id=event_id, patient=current["patient"], cohort=current["cohort"],
                 plan_id=plan_id, at=current["at"], evidence_id=current["evidence_id"])
    a, b = previous.get("risk_12m"), current.get("risk_12m")
    if a is None or b is None:
        return dict(event, type="missing_evidence")
    if current["horizon_months"] != 12 or not all(0 <= number(x) <= 1 for x in (a, b)):
        raise ValueError("Expected 12-month probabilities")
    return dict(event, type="new_prediction", comparable=True, previous_risk=a, current_risk=b)
