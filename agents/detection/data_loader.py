"""Load and index the provisional PredictMed synthetic input contract."""
from __future__ import annotations

import copy
import json
from collections import defaultdict
from pathlib import Path
from typing import Any, Mapping

from jsonschema import Draft202012Validator, FormatChecker

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SCHEMA = ROOT / "schemas" / "patient_dataset.schema.json"
DEFAULT_DATA = ROOT / "data" / "functional" / "PredictMed_Functional_Input.json"


class DatasetError(ValueError):
    """Input bundle cannot be safely indexed."""


class PatientNotFound(KeyError):
    """Requested patient is absent from the input bundle."""


def read_json(path: str | Path) -> dict:
    try:
        with Path(path).open(encoding="utf-8") as handle:
            value = json.load(handle, parse_constant=lambda token: _reject_constant(token))
    except (OSError, ValueError) as exc:
        raise DatasetError(f"Cannot read JSON {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise DatasetError(f"Expected JSON object: {path}")
    return value


def _reject_constant(token: str) -> None:
    raise ValueError(f"Nonstandard JSON constant: {token}")


class PatientDataLoader:
    """Indexes an immutable copy of the input. No test harness is read."""

    def __init__(self, data: Mapping[str, Any], schema: Mapping[str, Any] | None = None):
        self._data = copy.deepcopy(dict(data))
        schema = dict(schema) if schema is not None else read_json(DEFAULT_SCHEMA)
        Draft202012Validator.check_schema(schema)
        errors = sorted(
            Draft202012Validator(schema, format_checker=FormatChecker()).iter_errors(self._data),
            key=lambda e: tuple(map(str, e.absolute_path)),
        )
        if errors:
            details = "; ".join(f"{'/'.join(map(str,e.absolute_path))}: {e.message}" for e in errors[:8])
            raise DatasetError(f"Schema validation failed ({len(errors)}): {details}")
        tables = self._data["tables"]
        self._patients = {}
        self._events = {}
        self._by_patient = defaultdict(lambda: defaultdict(list))
        self._by_event = defaultdict(list)
        for row in tables["patients"]:
            pid = row["patient_id"]
            if pid in self._patients:
                raise DatasetError(f"Duplicate patient: {pid}")
            self._patients[pid] = row
        seen_version = set()
        for e in tables["events"]:
            eid = e["event_id"]
            if eid in self._events:
                raise DatasetError(f"Duplicate canonical event: {eid}")
            if e["patient_id"] not in self._patients:
                raise DatasetError(f"Unknown patient on event: {eid}")
            key = (e["patient_id"],e["source_id"],e["resource_id"],e["version_id"])
            if key in seen_version:
                raise DatasetError(f"Duplicate source resource version: {key}")
            seen_version.add(key)
            self._events[eid] = e
            self._by_patient[e["patient_id"]]["events"].append(e)
        for e in self._events.values():
            prev = e.get("supersedes_id")
            if prev:
                p = self._events.get(prev)
                if p is None or any(p[k] != e[k] for k in ("patient_id","source_id","resource_id")):
                    raise DatasetError(f"Broken/cross-resource supersedes reference: {e['event_id']}")
        for name, rows in tables.items():
            if name in {"patients","events"}:
                continue
            for row in rows:
                pid, eid = row["patient_id"], row["event_id"]
                event = self._events.get(eid)
                if pid not in self._patients or event is None or event["patient_id"] != pid:
                    raise DatasetError(f"Broken patient/event linkage in {name}: {pid}/{eid}")
                if event["event_type"] != name:
                    raise DatasetError(f"Event type mismatch: {eid}/{name}")
                self._by_patient[pid][name].append(row)
                self._by_event[eid].append((name,row))
        for eid in self._events:
            if len(self._by_event[eid]) != 1:
                raise DatasetError(f"Expected exactly one payload per event: {eid}")
        self.table_names = tuple(tables)

    @classmethod
    def from_json(cls, path: str | Path = DEFAULT_DATA, schema_path: str | Path = DEFAULT_SCHEMA):
        return cls(read_json(path), read_json(schema_path))

    @property
    def patient_ids(self) -> tuple[str,...]:
        return tuple(self._patients)

    @property
    def event_count(self) -> int:
        return len(self._events)

    def patient(self, patient_id: str) -> dict:
        if patient_id not in self._patients:
            raise PatientNotFound(patient_id)
        return copy.deepcopy(self._patients[patient_id])

    def records(self, patient_id: str) -> dict[str,list[dict]]:
        self.patient(patient_id)
        return {t: copy.deepcopy(self._by_patient[patient_id].get(t,[])) for t in self.table_names if t != "patients"}

    def event(self, event_id: str) -> dict:
        return copy.deepcopy(self._events[event_id])
