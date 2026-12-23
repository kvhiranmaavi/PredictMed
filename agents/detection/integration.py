"""Stateless, synthetic-only boundary for the backend developer.

Not an HTTP server, database, event consumer, clinical scheduler or authorization
service. No test harness, model adapter, persistence or side effects are exposed.
"""
from __future__ import annotations
import copy
import json
import re
from pathlib import Path
from jsonschema import Draft202012Validator, FormatChecker
from .data_loader import ROOT, DEFAULT_SCHEMA, PatientDataLoader, DatasetError, read_json
from .snapshot_builder import timestamp
from .workflow import DetectionWorkflow, POLICY_PATH, ML_PATH
from .routing import SCHEMA_PATH, validate_detection_output

INTERFACE_VERSION = "detection-integration-v1"
REQUEST_SCHEMA = ROOT / "schemas" / "detection_request.schema.json"
RESPONSE_SCHEMA = ROOT / "schemas" / "detection_integration_response.schema.json"


class IntegrationError(ValueError):
    """Safe backend-facing error; do not return raw exception details."""
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
    def as_dict(self):
        return {"code": self.code, "message": str(self)}


def _validator(schema_path):
    schema = read_json(schema_path)
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, format_checker=FormatChecker())


class DetectionService:
    """Create once in the backend; call assess with a refreshed single-patient bundle.

    Policy configuration belongs to the server, not the requesting client.
    All requests are research-only and never dispatch predictions.
    """
    def __init__(self, *, engine="python", input_schema=DEFAULT_SCHEMA,
                 output_schema=SCHEMA_PATH, request_schema=REQUEST_SCHEMA,
                 response_schema=RESPONSE_SCHEMA, policy_path=POLICY_PATH,
                 ml_path=ML_PATH, allowed_profiles=None):
        if engine not in ("python", "langgraph"):
            raise ValueError("Unknown engine")
        self.engine = engine
        self.input_schema = read_json(input_schema)
        self.output_schema = Path(output_schema)
        self.request_validator = _validator(request_schema)
        self.response_validator = _validator(response_schema)
        self.policy_path = Path(policy_path)
        self.ml_path = Path(ml_path)
        policy = read_json(self.policy_path)
        self.default_profile = policy["default_profile"]
        self.allowed_profiles = frozenset([self.default_profile] if allowed_profiles is None else allowed_profiles)
        if not self.allowed_profiles or not self.allowed_profiles <= set(policy["policies"]):
            raise ValueError("Unknown or empty server policy allowlist")
        if self.default_profile not in self.allowed_profiles:
            raise ValueError("Default profile must be allowed")

    def assess(self, request: dict) -> dict:
        # Require a finite, ordinary JSON request. Do not log submitted data.
        try:
            json.dumps(request, allow_nan=False)
        except (TypeError, ValueError, OverflowError, RecursionError):
            raise IntegrationError("INVALID_REQUEST", "Request must contain valid JSON values.") from None
        if not self.request_validator.is_valid(request):
            raise IntegrationError("INVALID_REQUEST", "Request does not match the integration request schema.")
        pid = request["patient_id"]
        cutoff = request["as_of_at"]
        bundle = request["patient_bundle"]
        profile = request.get("policy_profile", self.default_profile)
        if profile not in self.allowed_profiles:
            raise IntegrationError("PROFILE_NOT_ALLOWED", "Policy profile is not enabled for this service.")
        if bundle.get("data_origin") != "synthetic":
            raise IntegrationError("SYNTHETIC_ONLY", "Current interface accepts only the synthetic research contract.")
        try:
            instant = timestamp(cutoff)
        except DatasetError:
            raise IntegrationError("INVALID_REQUEST", "Assessment timestamp must include a valid timezone.") from None
        try:
            loader = PatientDataLoader(bundle, self.input_schema)
        except DatasetError:
            raise IntegrationError("INVALID_BUNDLE", "Canonical patient bundle is invalid.") from None
        if loader.patient_ids != (pid,):
            raise IntegrationError("PATIENT_SCOPE_MISMATCH", "Bundle must contain exactly the requested synthetic patient.")
        if request["trigger"] == "record_changed":
            eid = request["trigger_event_id"]
            try:
                event = loader.event(eid)
                visible = (timestamp(event["received_at"]) <= instant and timestamp(event["available_at"]) <= instant)
            except (KeyError, DatasetError):
                raise IntegrationError("TRIGGER_NOT_VISIBLE", "Trigger event is absent or has invalid visibility times.") from None
            if not visible or event["patient_id"] != pid:
                raise IntegrationError("TRIGGER_NOT_VISIBLE", "Trigger event is not available for this patient at the cutoff.")
        # No mock adapters, synthetic-test controls or prediction execution.
        workflow = DetectionWorkflow(loader, policy_path=self.policy_path, ml_path=self.ml_path,
                                     output_schema=self.output_schema, engine=self.engine)
        assessment = workflow.assess(pid, cutoff, profile)
        if "ML_PREDICTION" in assessment["routes"] or assessment["prediction_eligibility"]["status"] == "eligible":
            # Future changes must not silently enable dispatch through this interface.
            raise RuntimeError("Research-only ML dispatch guard triggered")
        validate_detection_output(assessment, self.output_schema)
        result = dict(interface_version=INTERFACE_VERSION, request_id=request["request_id"],
                      trigger=request["trigger"], engine=self.engine, research_only=True,
                      prediction_dispatch_allowed=False, assessment=assessment)
        self.response_validator.validate(result)
        return result


def synthetic_patient_bundle(dataset: dict, patient_id: str) -> dict:
    """Fixture convenience only: select every ledger version for one patient.

    Not a database ingestion adapter. Backend must fetch all relevant versions
    and linked rows under a consistent read; absence is not a negative fact.
    """
    if dataset.get("data_origin") != "synthetic" or not re.fullmatch(r"(?:SYN-[A-Za-z0-9_-]+|PM-B-[0-9]{4})", patient_id):
        raise IntegrationError("SYNTHETIC_ONLY", "Fixture helper is synthetic-only.")
    selected = {k: copy.deepcopy(v) for k, v in dataset.items() if k != "tables"}
    selected["tables"] = {name: [copy.deepcopy(row) for row in rows if row["patient_id"] == patient_id]
                          for name, rows in dataset["tables"].items()}
    if len(selected["tables"]["patients"]) != 1:
        raise IntegrationError("PATIENT_SCOPE_MISMATCH", "Fixture patient does not resolve uniquely.")
    return selected
