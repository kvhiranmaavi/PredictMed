"""Deterministic draft queue agent. It never changes assignments or schedules."""

from .clinical_reasoning import day, flag
from app.schemas.agents import (
    CareCoordinationOutput,
    CareSuggestion,
    ClinicalInformationSupportOutput,
    PatientDataAnalysisOutput,
)


def prioritize(summaries, assignments, capacity, work_date, minutes=20):
    if type(minutes) is not int or minutes <= 0:
        raise ValueError("Positive whole review minutes required")
    when = day(work_date)
    if not summaries:
        raise ValueError("No cases")
    mode = summaries[0]["synthetic_only"]
    slots, owners = {}, {}
    for row in capacity:
        if day(row["work_date"]) != when:
            continue
        nurse = row["team_id"], row["nurse_id"]
        if nurse in slots or flag(row["is_synthetic"]) != mode:
            raise ValueError("Duplicate or incompatible shift")
        shift, used = int(row["shift_minutes"]), int(row["already_booked_minutes"])
        if not 0 <= used <= shift:
            raise ValueError("Invalid shift")
        slots[nurse] = shift - used
    for row in assignments:
        key = row["member_key"]
        if key in owners or flag(row["is_synthetic"]) != mode:
            raise ValueError("Invalid assignment")
        owners[key] = row["team_id"], row["nurse_id"]
    result = {
        "work_date": when.isoformat(),
        "review_minutes": minutes,
        "synthetic_only": mode,
        "requires_nurse_approval": True,
        "proposed": [],
        "overflow": [],
        "data_review": [],
        "unassigned": [],
        "unallocated_alerts": [],
        "remaining_minutes": [],
    }
    seen = set()

    def order(case):
        risk = case["risk_12m"]
        return case["route"] != "clinical_review", -(risk if risk is not None else -1), case["member_key"]

    for case in sorted(summaries, key=order):
        key = case["member_key"]
        if key in seen or case["synthetic_only"] != mode or day(case["as_of"]) != when:
            raise ValueError("Duplicate, mixed-source or wrong-date case")
        seen.add(key)
        nurse = owners.get(key, (None, None))
        item = {
            "member_key": key,
            "team_id": nurse[0],
            "nurse_id": nurse[1],
            "route": case["route"],
            "risk_12m": case["risk_12m"],
            "alerts": case["alerts"],
            "requires_nurse_approval": True,
        }
        if case["route"] == "data_review":
            bucket = "data_review"
        elif nurse not in slots:
            bucket = "unassigned"
        elif slots[nurse] < minutes:
            bucket = "overflow"
        else:
            bucket = "proposed"
            slots[nurse] -= minutes
        result[bucket].append(item)
        if case["alerts"] and bucket != "proposed":
            result["unallocated_alerts"].append(key)
    result["remaining_minutes"] = [
        {"team_id": team, "nurse_id": nurse, "minutes": available}
        for (team, nurse), available in sorted(slots.items())
    ]
    return result


def coordinate_patient_review(
    analysis: PatientDataAnalysisOutput,
    clinical_support: ClinicalInformationSupportOutput,
) -> CareCoordinationOutput:
    """Return review proposals only; never assign staff or write a care action."""
    data = PatientDataAnalysisOutput.model_validate(analysis)
    support = ClinicalInformationSupportOutput.model_validate(clinical_support)
    if data.patient_id != support.patient_id:
        raise ValueError("Patient analysis and clinical support identifiers differ")

    suggestions: list[CareSuggestion] = []
    if data.missing_fields:
        suggestions.append(CareSuggestion(
            kind="review_record_completeness",
            review_priority="data_quality_review",
            summary="A human reviewer may check whether the listed source fields are available in an approved source.",
            source_components=["patient_data_analysis", "clinical_information_support"],
        ))
    if data.inconsistent_fields:
        suggestions.append(CareSuggestion(
            kind="review_data_consistency",
            review_priority="data_quality_review",
            summary="A human reviewer may resolve the reported structural data issues against their source records.",
            source_components=["patient_data_analysis", "clinical_information_support"],
        ))
    if "calendar_dates_unavailable" in support.review_flags:
        suggestions.append(CareSuggestion(
            kind="review_observation_provenance",
            review_priority="provenance_review",
            summary="A human reviewer may establish whether dated, cutoff-aware observations are available before any longitudinal use.",
            source_components=["patient_data_analysis", "clinical_information_support"],
        ))
    return CareCoordinationOutput(
        patient_id=data.patient_id,
        suggestions=suggestions,
        assignments_changed=False,
        clinical_actions_taken=False,
    )
