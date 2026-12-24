"""Detection-only orchestration. No model inference or clinical action dispatch."""
from __future__ import annotations
from pathlib import Path
from typing import TypedDict
from .data_loader import ROOT, DEFAULT_DATA, DEFAULT_SCHEMA, PatientDataLoader, read_json
from .snapshot_builder import SnapshotBuilder
from .screening import evaluate_screening, load_screening_policy
from .testing_assessment import evaluate_testing, load_testing_policy
from .monitoring import evaluate_monitoring, load_monitoring_policy
from .clinical_review import evaluate_clinical_review, load_clinical_policy
from .ml_eligibility import evaluate_ml_eligibility, load_ml_policy, EligibilityAdapter, EndpointTestEvidence
from .routing import compose_routing, SCHEMA_PATH

POLICY_PATH = ROOT / "config" / "Policy_Profiles.json"
ML_PATH = ROOT / "config" / "ml_policy.json"


class DetectionState(TypedDict, total=False):
    patient_id: str
    as_of_at: str
    profile: str
    synthetic_test_mode: bool
    mock_mode: bool
    adapter: EligibilityAdapter | None
    mock_endpoint: EndpointTestEvidence | None
    snapshot: dict
    screening: dict
    testing: dict
    monitoring: dict
    clinical: dict
    eligibility: dict
    result: dict


class DetectionWorkflow:
    """One independently assessed patient per invocation; no implicit fixture access.

    Build a new instance with a refreshed validated bundle when backend data changes.
    Both engines execute the same node functions and return the same public schema.
    """
    def __init__(self, loader: PatientDataLoader, *, policy_path=POLICY_PATH,
                 ml_path=ML_PATH, output_schema=SCHEMA_PATH, engine="python"):
        self.loader = loader
        self.builder = SnapshotBuilder(loader)
        self.policy_path = Path(policy_path)
        self.default_profile = read_json(policy_path)["default_profile"]
        self.ml_policy = load_ml_policy(ml_path)
        self.output_schema = Path(output_schema)
        self.engine = engine
        self.nodes = (
            ("snapshot", self._snapshot), ("screening", self._screening),
            ("testing", self._testing), ("monitoring", self._monitoring),
            ("clinical", self._clinical), ("eligibility", self._eligibility),
            ("routing", self._routing),
        )
        self.graph = None
        if engine == "langgraph":
            try:
                from langgraph.graph import StateGraph, START, END
            except ImportError as exc:
                raise RuntimeError("Install detection-workflow-requirements.txt to use LangGraph") from exc
            graph = StateGraph(DetectionState)
            for name, node in self.nodes:
                graph.add_node("do_" + name, node)
            names = ["do_" + name for name, _ in self.nodes]
            for left, right in zip([START] + names, names + [END]):
                graph.add_edge(left, right)
            self.graph = graph.compile()
        elif engine != "python":
            raise ValueError("Unknown workflow engine")

    @classmethod
    def from_files(cls, data=DEFAULT_DATA, schema=DEFAULT_SCHEMA, **kwargs):
        return cls(PatientDataLoader.from_json(data, schema), **kwargs)

    def _snapshot(self, s):
        return {"snapshot": self.builder.build(s["patient_id"], s["as_of_at"])}

    def _screening(self, s):
        return {"screening": evaluate_screening(s["snapshot"], load_screening_policy(s["profile"], self.policy_path))}

    def _testing(self, s):
        return {"testing": evaluate_testing(s["snapshot"], s["screening"],
                    load_testing_policy(s["profile"], self.policy_path),
                    synthetic_test_mode=s["synthetic_test_mode"])}

    def _monitoring(self, s):
        return {"monitoring": evaluate_monitoring(s["snapshot"], s["screening"], s["testing"],
                    load_monitoring_policy(s["profile"], self.policy_path))}

    def _clinical(self, s):
        return {"clinical": evaluate_clinical_review(s["snapshot"], s["screening"], s["testing"],
                    s["monitoring"], load_clinical_policy(s["profile"], self.policy_path))}

    def _eligibility(self, s):
        return {"eligibility": evaluate_ml_eligibility(s["snapshot"], s["screening"], s["monitoring"],
                    s["clinical"], self.ml_policy, adapter=s["adapter"],
                    synthetic_test_mode=s["mock_mode"], mock_endpoint=s["mock_endpoint"])}

    def _routing(self, s):
        return {"result": compose_routing(s["snapshot"], s["screening"], s["testing"],
                    s["monitoring"], s["clinical"], s["eligibility"],
                    schema_path=self.output_schema, synthetic_test_mode=s["mock_mode"],
                    approach_days=load_monitoring_policy(s["profile"], self.policy_path).approach_days)}

    def assess(self, patient_id: str, as_of_at: str, profile: str | None = None, *,
               adapter: EligibilityAdapter | None = None,
               synthetic_test_mode=False, mock_endpoint: EndpointTestEvidence | None = None) -> dict:
        mock_mode = mock_endpoint is not None or (adapter is not None and adapter.mock_only)
        if (mock_mode and not synthetic_test_mode) or (synthetic_test_mode and not patient_id.startswith("SYN-")):
            raise ValueError("Synthetic controls are test-only")
        if synthetic_test_mode and adapter is not None and not adapter.mock_only:
            raise ValueError("Real adapter cannot run with synthetic controls")
        state: DetectionState = dict(patient_id=patient_id, as_of_at=as_of_at,
            profile=profile if profile is not None else self.default_profile,
            synthetic_test_mode=synthetic_test_mode, mock_mode=bool(mock_mode),
            adapter=adapter, mock_endpoint=mock_endpoint)
        if self.graph is not None:
            state = self.graph.invoke(state)
        else:
            for _, node in self.nodes:
                state.update(node(state))
        return state["result"]
