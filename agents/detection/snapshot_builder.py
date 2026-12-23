"""Construct patient-specific point-in-time evidence without future-data leakage."""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .data_loader import DatasetError, PatientDataLoader
from .data_validator import issue, validate_visible


def timestamp(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError("explicit timezone required")
        return parsed
    except (ValueError, TypeError, AttributeError) as exc:
        raise DatasetError(f"Invalid timezone-aware timestamp: {value!r}") from exc


def known_effective(value: str, cutoff: datetime, timezone: ZoneInfo) -> bool:
    """Date-only evidence is compared to the patient's local calendar date."""
    if isinstance(value, str) and len(value) == 10:
        try:
            return date.fromisoformat(value) <= cutoff.astimezone(timezone).date()
        except ValueError as exc:
            raise DatasetError(f"Invalid date: {value}") from exc
    return timestamp(value) <= cutoff


class SnapshotBuilder:
    def __init__(self, loader: PatientDataLoader):
        self.loader = loader

    def build(self, patient_id: str, as_of_at: str) -> dict:
        cutoff = timestamp(as_of_at)
        patient = self.loader.patient(patient_id)
        try:
            timezone = ZoneInfo(patient["care_timezone"])
        except (TypeError, ZoneInfoNotFoundError) as exc:
            raise DatasetError("Missing or unknown patient timezone") from exc

        records = self.loader.records(patient_id)
        all_events = {e["event_id"]: e for e in records.pop("events")}
        eligible, review_events, excluded = {}, {}, {}
        findings = []
        for eid,e in all_events.items():
            try:
                arrived = timestamp(e["received_at"])
                available = timestamp(e["available_at"])
            except DatasetError:
                excluded[eid] = "invalid_visibility_timestamp"
                findings.append(issue("INVALID_VISIBILITY_TIMESTAMP",[eid],"Cannot establish whether event was visible."))
                continue
            if arrived > cutoff or available > cutoff:
                excluded[eid] = "not_yet_visible"
                continue
            if available < arrived:
                review_events[eid] = e
                findings.append(issue("INVALID_EVENT_CHRONOLOGY",[eid],"Availability precedes receipt."))
                continue
            try:
                effective = known_effective(e["effective_at"],cutoff,timezone)
            except DatasetError:
                review_events[eid] = e
                findings.append(issue("INVALID_EFFECTIVE_TIME",[eid],"Cannot establish event effective time."))
                continue
            if not effective:
                review_events[eid] = e
                findings.append(issue("FUTURE_EFFECTIVE_EVENT",[eid],"Received event has a future clinical effective date; excluded from assessment facts."))
                continue
            eligible[eid] = e

        # A visible explicit correction remains authoritative even if the
        # older version arrives later. Never use version strings as dates.
        superseded = set()
        cyclic = set()
        for eid in eligible:
            visited = {eid}
            parent = all_events[eid].get("supersedes_id")
            while parent:
                if parent in visited:
                    cyclic.update(visited)
                    break
                visited.add(parent)
                if parent in eligible:
                    superseded.add(parent)
                # Do not read a not-yet-visible intermediary version.
                if parent not in eligible:
                    break
                parent = eligible[parent].get("supersedes_id")
        for eid in cyclic & eligible.keys():
            review_events[eid] = eligible.pop(eid)
        if cyclic:
            findings.append(issue("CYCLIC_VERSION_CHAIN",sorted(cyclic & (review_events.keys() | eligible.keys())),"Cyclic version chain quarantined."))
        for eid in superseded & eligible.keys():
            eligible.pop(eid)
            excluded[eid] = "superseded"

        groups = defaultdict(list)
        for eid,e in eligible.items():
            groups[(e["source_id"],e["resource_id"])].append(eid)
        for ids in groups.values():
            if len(ids)>1:
                findings.append(issue("AMBIGUOUS_RESOURCE_VERSION",ids,"Multiple visible version tips without explicit ordering."))
                for eid in ids:
                    review_events[eid] = eligible.pop(eid)

        selected = {name:[r for r in rows if r["event_id"] in eligible] for name,rows in records.items()}
        quality, states = validate_visible(selected,eligible)
        findings.extend(quality)
        tables, review_tables = {}, {}
        for name,rows in records.items():
            tables[name],review_tables[name]=[],[]
            for row in rows:
                eid=row["event_id"]
                if eid in review_events:
                    review_tables[name].append(row)
                elif eid in eligible:
                    if eligible[eid].get("validation_state")!="accepted" or states.get(eid,"accepted")!="accepted":
                        review_tables[name].append(row)
                        if name not in {"lab_observations","clinical_observations"}:
                            findings.append(issue("SOURCE_QUARANTINED",[eid],"Source did not accept fact."))
                    else:
                        tables[name].append(row)
        # Demographics have no event versions in v1; mask documented future
        # death rather than asserting that a patient was alive at cutoff.
        if patient.get("deceased_status") is True:
            death_at=patient.get("deceased_at")
            try:
                known=bool(death_at) and known_effective(death_at,cutoff,timezone)
            except DatasetError:
                known=False
            if not known:
                patient["deceased_status"]=None
                patient["deceased_at"]=None
                findings.append(issue("DEATH_STATUS_NOT_AS_OF",[],"Unversioned death status cannot be established at cutoff."))
        return {
            "patient_id":patient_id,
            "as_of_at":cutoff.isoformat(),
            "patient":patient,
            "tables":tables,
            "review_tables":review_tables,
            "observation_states":states,
            "selected_events":eligible,
            "review_events":review_events,
            "findings":findings,
            # Audit only. Never use existence/count of future event IDs as
            # evidence for a clinical or ML routing decision.
            "audit":{"excluded_event_reasons":excluded},
        }
