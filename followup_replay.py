"""Offline synthetic fixture only. Never use CSV reviewer IDs as authentication."""
import csv
import json
import sys
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

from predictmed_agents.followup import FollowUpAgent, Policy, time
from predictmed_agents.followup_adapter import proposal


def stamp(day):
    return date.fromisoformat(day).isoformat() + "T00:00:00Z"


def simulate(draft, rows, policy):
    agent = FollowUpAgent(policy)
    summaries = {s["member_key"]: s for s in draft["summaries"]}
    plans, pending, tasks, audit, sources = {}, {}, {}, [], []

    def apply(event, reviewer=None):
        key = event["patient"]
        if reviewer:
            event["reviewer_id"] = reviewer
        result = agent.process(event, plan=plans.get(key), authorized_reviewer=bool(reviewer))
        plans[key] = result["plan"]
        for task in result["tasks"]:
            tasks.setdefault(task["id"], task)
        audit.append(dict(result["audit"], state=result["plan"]["state"],
                          task_ids=result["task_ids"], event_json=result["event_json"]))

    for r in sorted(rows, key=lambda x: date.fromisoformat(x["available_at"])):
        key, pid, nurse = r["member_key"], r["plan_id"], r["nurse_id"]
        summary = summaries[key]
        if r["is_synthetic"] != "1" or summary["synthetic_only"] is not True:
            raise ValueError("Synthetic replay only")
        at, kind = stamp(r["available_at"]), r["event_type"]
        ref = "/".join((r["case_id"], r["task_id"], kind, r["available_at"]))
        base = dict(patient=key, cohort="synthetic", plan_id=pid, at=at)
        record = dict(source=r, reference=ref, disposition="applied")
        sources.append(record)
        if kind == "review_requested":
            event = proposal(summary, draft["queue"], plan_id=pid,
                             decision_id=r["case_id"], at=at)
            if event["monitoring"][0]["care"]["nurse_id"] != nurse:
                raise ValueError("Assignment mismatch")
            apply(event)
            continue
        plan = plans[key]
        if (pid != plan["id"] or r["case_id"] != plan["care_decision_id"]
                or nurse != plan["monitoring"][0]["care"]["nurse_id"]):
            raise ValueError("Source linkage mismatch")
        if kind == "approved":
            pending[key] = (nurse, ref)
            record["disposition"] = "approval recorded; waiting for dated order"
        elif kind == "ordered" and key in pending:
            reviewer, approval = pending.pop(key)
            due = stamp(r["detail"].removeprefix("due "))
            apply(dict(base, type="approve", id=approval, due=due, order_ref=ref), reviewer)
            apply(dict(base, type="schedule", id=ref), nurse)
        elif kind == "rejected":
            apply(dict(base, type="reject", id=ref), nurse)
        elif kind in ("modified", "booked", "ordered"):
            record["disposition"] = "held for explicit approval of plan"
        elif kind == "followup":
            if plan["state"] != "scheduled":
                record["disposition"] = "outcome retained only; no approved schedule"
                continue
            reminder = time(plan["due"]) - timedelta(days=policy.reminder_days)
            if time(plan["last_at"]) <= reminder < time(at):
                apply(dict(base, type="tick", at=reminder.isoformat(),
                           id=pid + "/timer/" + reminder.isoformat()))
            if r["detail"] == "completed":
                apply(dict(base, type="complete", id=ref, completion_evidence_id=ref), nurse)
            elif r["detail"] in ("overdue", "escalated"):
                apply(dict(base, type="tick", id=ref))
            else:
                raise ValueError("Unknown outcome")
        else:
            raise ValueError("Unsupported fixture event")
    audit.sort(key=lambda a: time(a["at"]))
    return dict(plans=list(plans.values()), audit=audit, sources=sources,
                tasks=list(tasks.values()), reminders=[t for t in tasks.values() if t["kind"] == "reminder"],
                escalations=[t for t in tasks.values() if t["kind"] == "escalation"])


if __name__ == "__main__":
    from care_replay import replay
    sim, out = map(Path, sys.argv[1:3])
    policy = Policy(**json.loads(Path("followup_demo.json").read_text()))
    replay(sim, out)
    draft = json.loads((out / "draft.json").read_text())
    with (sim / "replay/care_events.csv").open(encoding="utf-8-sig", newline="") as f:
        results = simulate(draft, csv.DictReader(f), policy)
    for name, data in results.items():
        (out / (name + ".json")).write_text(json.dumps(data, indent=2, allow_nan=False))
    print(Counter(p["state"] for p in results["plans"]))
    print({k:len(v) for k,v in results.items()})
