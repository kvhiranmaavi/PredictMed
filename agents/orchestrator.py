"""Synthetic-only orchestrator connecting Detection to review worklists.

This is a local deterministic research prototype. It does not execute a model
route, contact patients, or make clinical decisions. The result is for review.
"""
from __future__ import annotations

import copy
from typing import TypedDict

from agents.detection.routing import ACTIONS
from agents.detection.integration import DetectionService
from agents.detection.data_loader import PatientDataLoader


class State(TypedDict, total=False):
    request: dict
    response: dict
    prediction: dict
    reasoning: dict
    follow_up: list
    result: dict


class PredictMedOrchestrator:
    def __init__(self, engine="langgraph", model_metadata=None):
        self.service = DetectionService(engine=engine)
        self.engine = engine
        self.model_metadata = copy.deepcopy(model_metadata)
        self.nodes = [self._detect, self._prediction_gate, self._reason,
                      self._propose_followup, self._compose]
        self.graph = None
        if engine == "langgraph":
            from langgraph.graph import StateGraph, START, END
            graph = StateGraph(State)
            names = ["detect", "prediction_gate", "reason", "propose_followup", "compose"]
            for name, node in zip(names, self.nodes):
                graph.add_node(name, node)
            for left, right in zip([START] + names, names + [END]):
                graph.add_edge(left, right)
            self.graph = graph.compile()

    def _detect(self, s):
        return {"response": self.service.assess(s["request"])}

    def _prediction_gate(self, s):
        result = s["response"]
        assessment = result["assessment"]
        pred = assessment["prediction_eligibility"]
        if (result["prediction_dispatch_allowed"] is not False
                or pred["status"] == "eligible" or "ML_PREDICTION" in assessment["routes"]):
            raise RuntimeError("Unexpected authorization in research interface")
        return {"prediction": {"status": "blocked", "risk_12m": None,
                "eligibility_status": pred["status"],
                "reasons": list(pred["reason_codes"]),
                "artifact_metadata": self.model_metadata,
                "dispatch_allowed": False,
                "contract_status": "owner_approval_and_canonical_mapping_pending"}}

    def _reason(self, s):
        assessment = s["response"]["assessment"]
        c = assessment["clinical_assessment"]
        # Evidence-preserving summarizer, not an independent medical inference.
        return {"reasoning": {"source_assessment_id": assessment["assessment_id"],
                "ckd_status": c["ckd_status"], "chronicity_status": c["chronicity_status"],
                "gfr_category": c["gfr_category"], "albuminuria_category": c["albuminuria_category"],
                "acute_review_status": c["acute_review_status"],
                "finding_ids": [f["finding_id"] for f in c["findings"]],
                "actions": [{"route": route, "description": ACTIONS[route]}
                            for route in assessment["routes"] if route != "NO_ACTION_REQUIRED"]}}

    def _propose_followup(self, s):
        assessment = s["response"]["assessment"]
        # Do not close a task merely because a finding disappears. No persistent
        # history is available, and no proposed task has clinician approval.
        actions = s["reasoning"]["actions"]
        return {"follow_up": [{"patient_id": assessment["patient_id"],
                "assessment_id": assessment["assessment_id"], **action,
                "status": "awaiting_human_review", "executed": False}
                for action in actions]}

    def _compose(self, s):
        response = s["response"]
        assessment = response["assessment"]
        return {"result": {"research_only": True, "patient_id": assessment["patient_id"],
                "as_of_at": assessment["as_of_at"], "detection": response,
                "prediction": s["prediction"], "reasoning": s["reasoning"],
                "follow_up_proposals": s["follow_up"],
                "next_reassessment_at": assessment["next_reassessment_at"]}}

    def assess(self, request):
        state = {"request": request}
        if self.graph is not None:
            return self.graph.invoke(state)["result"]
        for node in self.nodes:
            state.update(node(state))
        return state["result"]

    def assess_dataset(self, dataset, patient_ids, cutoff):
        if dataset.get("data_origin") != "synthetic":
            raise ValueError("Synthetic research dataset required")
        loader = PatientDataLoader(dataset)
        patient_ids = list(patient_ids)
        if len(set(patient_ids)) != len(patient_ids):
            raise ValueError("Duplicate patient requested")
        metadata = {k: v for k, v in dataset.items() if k != "tables"}
        rows = []
        queue = []
        for pid in patient_ids:
            bundle = {**metadata, "tables": {"patients": [loader.patient(pid)], **loader.records(pid)}}
            request = {"interface_version": "detection-integration-v1",
                       "request_id": f"orchestrator-{pid}", "patient_id": pid,
                       "as_of_at": cutoff, "trigger": "manual",
                       "patient_bundle": bundle}
            row = self.assess(request)
            rows.append(row)
            if row["follow_up_proposals"]:
                urgently_flagged = row["reasoning"]["acute_review_status"] == "urgent_review"
                queue.append({"patient_id": pid, "assessment_id": row["reasoning"]["source_assessment_id"],
                              "urgent_flag_from_detection": urgently_flagged,
                              "routes": [x["route"] for x in row["follow_up_proposals"]],
                              "approval_status": "awaiting_human_review"})
        # Only preserve already flagged urgent cases first. No inferred risk
        # ranking, resource allocation or SDOH weighting is introduced.
        queue.sort(key=lambda x: (not x["urgent_flag_from_detection"], x["patient_id"]))
        return {"research_only": True, "assessment_count": len(rows),
                "prediction_count": 0, "review_queue_count": len(queue),
                "review_queue": queue, "assessment_results": rows}
