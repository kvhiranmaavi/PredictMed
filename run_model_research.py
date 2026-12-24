"""Offline scoring demo using explicit fictional normalized ROUTE inputs."""
import argparse
import json
from pathlib import Path
from agents.inference_adapter import ResearchModel


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--model-root", type=Path, default=Path("."))
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    model = ResearchModel(args.model_root)
    # Entirely illustrative, not selected from the training cohort and not
    # associated with any Detection patient. No patient identifier is joined.
    baseline = {"age": 65, "gender": 1, "SBP": 130, "BMI": 24,
                "Hb": 12, "Alb": 4, "Cr": 1.4, "UPCR": 0.3,
                "hypertension": 1, "diabetes": 0, "prevalence of CVD": 0,
                "use of RAASi": 1, "use of CCB": 0, "use of diuretics": 0,
                "urinary occult blood": 0}
    row, filled = model.prepare(baseline, [55, 52, 48])
    result = {"demo_only": True, "linked_detection_patient": None,
              "baseline": baseline, "egfr_month_0_6_12": [55, 52, 48],
              "features": row, "imputed_fields": filled, **model.score_prepared_research(row)}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
    print(json.dumps({k: result[k] for k in ("demo_only", "research_risk_12m",
                                            "prediction_dispatch_allowed")}, indent=2))


if __name__ == "__main__":
    main()
