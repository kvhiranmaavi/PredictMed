"""Deterministic, non-autonomous research summary agent."""

from datetime import datetime
from math import isfinite, fsum

from app.schemas.agents import ClinicalInformationSupportOutput, PatientDataAnalysisOutput, SupportFinding


def day(value):
    return datetime.fromisoformat(str(value)).date()


def flag(value):
    normalized = str(value).lower()
    if normalized in ("1", "true"):
        return True
    if normalized in ("0", "false"):
        return False
    raise ValueError("Expected an explicit boolean or 0/1")


def number(value):
    if isinstance(value, bool) or not isfinite(float(value)):
        raise ValueError("Expected a finite number")
    return float(value)


def clinical_reasoning(score, timeline, evidence=None):
    """Summarize one screened, synthetic prediction and its as-of history."""
    key = score["member_key"]
    cutoff = day(score["as_of"])
    synthetic = flag(score["synthetic_only"])
    if not key or not str(key).strip():
        raise ValueError("Missing member key")
    status = score["eligibility"]
    alerts, notes = [], []
    observations = {}
    if status == "clinical_review" or flag(score["sudden_drop_review"]):
        alerts.append("Layer 1 clinical review flag")
    for row in timeline:
        if row["member_key"] != key:
            raise ValueError("Mixed member history")
        observed_date = day(row["date"])
        if observed_date > cutoff or (row.get("available_at") and day(row["available_at"]) > cutoff):
            continue
        if row.get("egfr") in (None, ""):
            continue
        value = number(row["egfr"])
        if value <= 0 or observed_date in observations:
            raise ValueError("Invalid or duplicate timeline measurement")
        observations[observed_date] = {
            "date": observed_date.isoformat(),
            "egfr": value,
            "g_category": row.get("g_category") or None,
            "a_category": row.get("a_category") or None,
        }
    visits = [observations[key_date] for key_date in sorted(observations)]
    risk = None
    if status == "research_scored":
        risk = number(score["risk_12m"])
        if not 0 <= risk <= 1:
            raise ValueError("Risk outside [0,1]")
        if cutoff not in observations or len(visits) < 3:
            notes.append("Scored record missing supporting history. Check input pairing.")
            risk = None
    else:
        notes.append("Prediction withheld by upstream pipeline: " + status)
    lines = [
        "12-month progression estimate %.2f%%." % (100 * risk)
        if risk is not None else "No usable risk estimate."
    ]
    if visits:
        lines.append("Observed eGFR: " + ", ".join(
            "%s %.1f" % (visit["date"], visit["egfr"]) for visit in visits
        ) + ".")
    drivers, slope, medication = [], None, None
    if evidence is not None:
        if (
            evidence["member_key"] != key or day(evidence["as_of"]) != cutoff
            or flag(evidence["synthetic_only"]) != synthetic
        ):
            raise ValueError("Evidence does not match member/date/source")
        if evidence.get("independent_review") is not None and flag(evidence["independent_review"]):
            alerts.append("Independent review requested by upstream assessment")
        if evidence.get("medication_pattern"):
            if not synthetic:
                raise ValueError("Medication patterns restricted to simulation")
            medication = evidence["medication_pattern"]
            lines.append("Simulated medication pattern: " + str(medication) + ".")
        if evidence.get("lmm_slope_year") is not None:
            slope = number(evidence["lmm_slope_year"])
            lines.append("Fitted eGFR slope %+.2f per year." % slope)
        if risk is not None and "shap" in evidence:
            try:
                explanation = evidence["shap"]
                parts = {name: number(value) for name, value in explanation["contributions"].items()}
                reference = number(explanation["reference_probability"])
                if (
                    explanation["member_key"] != key or not parts or not 0 <= reference <= 1
                    or abs(number(explanation["predicted_risk"]) - risk) > 1e-6
                    or abs(reference + fsum(parts.values()) - risk) > 1e-6
                ):
                    raise ValueError()
                drivers = [
                    {"feature": name, "contribution_pp": round(100 * parts[name], 5)}
                    for name in sorted(parts, key=lambda item: (-abs(parts[item]), item))[:3]
                    if parts[name]
                ]
            except (ValueError, TypeError, AttributeError, KeyError, OverflowError):
                notes.append("SHAP mismatch. Explanation withheld.")
    if not drivers:
        notes.append("No verified nonzero SHAP drivers available.")
    else:
        lines.append("Model contributions: " + ", ".join(
            "%s %+.2f pp" % (item["feature"].replace("_", " "), item["contribution_pp"])
            for item in drivers
        ) + ".")
    if not medication:
        notes.append("Medication pattern unavailable.")
    route = "clinical_review" if alerts else "data_review" if risk is None else "risk_review"
    return {
        "member_key": key,
        "as_of": cutoff.isoformat(),
        "synthetic_only": synthetic,
        "eligibility": status,
        "flags": score.get("flags", ""),
        "event_flags": score.get("event_flags", ""),
        "route": route,
        "alerts": alerts,
        "risk_12m": risk,
        "observations": visits,
        "lmm_slope_year": slope,
        "drivers": drivers,
        "medication_pattern": medication,
        "summary": " ".join(lines),
        "limitations": notes,
        "requires_nurse_approval": True,
    }


def clinical_information_support(analysis: PatientDataAnalysisOutput) -> ClinicalInformationSupportOutput:
    """Describe validated source data and review gaps without diagnosis or treatment."""
    data = PatientDataAnalysisOutput.model_validate(analysis)
    findings: list[SupportFinding] = []
    review_flags: list[str] = []
    if data.observations:
        sources = [
            f"{observation.source}:visit_month={observation.nominal_visit_month}"
            for observation in data.observations
        ]
        summary = "; ".join(
            f"eGFR {observation.value:g} at nominal visit month "
            f"{observation.nominal_visit_month}"
            for observation in data.observations
        ) + ". Calendar observation dates are unavailable."
        findings.append(SupportFinding(
            code="recorded_history_summary",
            summary=summary,
            sources=sources,
            clinician_review_required=False,
        ))
    if data.missing_fields:
        review_flags.append("missing_fields")
        findings.append(SupportFinding(
            code="missing_fields",
            summary="The source record has fields with no recorded value: " + ", ".join(data.missing_fields) + ".",
            sources=["PatientService:clinical/baseline.csv"],
            clinician_review_required=True,
        ))
    if data.inconsistent_fields:
        review_flags.append("inconsistent_values")
        findings.append(SupportFinding(
            code="inconsistent_values",
            summary=f"The data analysis identified {len(data.inconsistent_fields)} structural consistency issue(s).",
            sources=sorted({issue.source for issue in data.inconsistent_fields}),
            clinician_review_required=True,
        ))
    if any("Calendar observation dates" in limitation for limitation in data.limitations):
        review_flags.append("calendar_dates_unavailable")
        findings.append(SupportFinding(
            code="calendar_dates_unavailable",
            summary="History contains nominal visit months but no calendar dates or availability timestamps.",
            sources=["PatientService:clinical/history.csv"],
            clinician_review_required=True,
        ))
    return ClinicalInformationSupportOutput(
        patient_id=data.patient_id,
        findings=findings,
        review_flags=review_flags,
        limitations=[
            "Summaries restate supplied records and do not infer disease status or treatment.",
            "No clinical prediction or feature-attribution evidence was supplied to this component.",
        ],
    )
