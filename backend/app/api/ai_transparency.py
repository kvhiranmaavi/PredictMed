"""Read-only presentation of existing internal evaluation artifacts; never loads joblib."""
import csv
import json
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException

from app.api.auth import require_roles
from app.core.config import PROJECT_ROOT
from app.db.models import UserAccount

router = APIRouter(prefix="/admin/ai-transparency", tags=["research AI transparency"])
PROJECT = PROJECT_ROOT / "models" / "PredictMed_Complete_Project" / "PredictMed_Project" / "PredictMed_Project"
DATASET = PROJECT_ROOT / "models" / "PredictMed_Complete_Project" / "PredictMed_Dataset_Linked" / "PredictMed_Dataset"


def weighted_auc(rows: list[dict]) -> float | None:
    cases = [row for row in rows if row["event"] == 1]
    controls = [row for row in rows if row["event"] == 0 and row["time_months"] == 12]
    case_weight = sum(row["ipcw"] for row in cases)
    control_weight = sum(row["ipcw"] for row in controls)
    if not case_weight or not control_weight:
        return None
    concordant = 0.0
    for case in cases:
        for control in controls:
            if case["risk_12m"] > control["risk_12m"]:
                concordant += case["ipcw"] * control["ipcw"]
            elif case["risk_12m"] == control["risk_12m"]:
                concordant += 0.5 * case["ipcw"] * control["ipcw"]
    return concordant / (case_weight * control_weight)


def subgroup_metrics(rows: list[dict]) -> dict:
    cases = [row for row in rows if row["event"] == 1]
    controls = [row for row in rows if row["event"] == 0 and row["time_months"] == 12]
    early = len(rows) - len(cases) - len(controls)
    case_weight = sum(row["ipcw"] for row in cases)
    control_weight = sum(row["ipcw"] for row in controls)
    threshold = 0.20
    sensitivity = sum(row["ipcw"] for row in cases if row["risk_12m"] >= threshold) / case_weight if case_weight else None
    specificity = sum(row["ipcw"] for row in controls if row["risk_12m"] < threshold) / control_weight if control_weight else None
    brier = sum(row["ipcw"] * (row["event"] - row["risk_12m"]) ** 2 for row in rows) / len(rows) if rows else None
    warnings = []
    if len(rows) < 50:
        warnings.append("fewer than 50 patients")
    if len(cases) < 10:
        warnings.append("fewer than 10 progression events")
    if len(controls) < 10:
        warnings.append("fewer than 10 known controls")
    return {"patients": len(rows), "events": len(cases), "known_controls": len(controls), "early_censored": early, "sensitivity": sensitivity, "specificity": specificity, "roc_auc": weighted_auc(rows), "brier": brier, "caution": warnings}


def load_subgroups() -> list[dict]:
    prediction_path = PROJECT / "reference_run" / "models" / "outer_predictions.csv"
    target_path = DATASET / "outcomes" / "targets.csv"
    baseline_path = DATASET / "clinical" / "baseline.csv"
    if not all(path.is_file() for path in (prediction_path, target_path, baseline_path)):
        raise FileNotFoundError("The audited subgroup evaluation input files are missing")
    targets = {}
    with target_path.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            targets[row["member_key"]] = {"time_months": int(row["time_months"]), "event": int(row["event"])}
    baseline = {}
    with baseline_path.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            baseline[row["member_key"]] = row
    rows = []
    with prediction_path.open(encoding="utf-8-sig", newline="") as stream:
        for prediction in csv.DictReader(stream):
            key = prediction["member_key"]
            if key not in targets or key not in baseline:
                raise ValueError("The archived subgroup inputs do not share the same cohort")
            rows.append({
                "member_key": key,
                "risk_12m": float(prediction["risk_12m"]),
                "ipcw": float(prediction["ipcw"]),
                **targets[key],
                "age": int(float(baseline[key]["age"])),
                "sex_code": int(float(baseline[key]["gender"])),
                "diabetes": int(float(baseline[key]["diabetes"])),
                "hypertension": int(float(baseline[key]["hypertension"])),
            })
    if len(rows) != 747 or len({row["member_key"] for row in rows}) != len(rows):
        raise ValueError("The archived out-of-fold subgroup cohort must contain 747 unique members")
    groups = []
    specifications = [
        ("Age", [("18–64", lambda item: 18 <= item["age"] < 65), ("65–74", lambda item: 65 <= item["age"] < 75), ("75+", lambda item: item["age"] >= 75)]),
        ("Recorded sex", [("Male", lambda item: item["sex_code"] == 1), ("Female", lambda item: item["sex_code"] == 2)]),
        ("Diabetes", [("No", lambda item: item["diabetes"] == 0), ("Yes", lambda item: item["diabetes"] == 1)]),
        ("Hypertension", [("No", lambda item: item["hypertension"] == 0), ("Yes", lambda item: item["hypertension"] == 1)]),
    ]
    for attribute, labels in specifications:
        for label, predicate in labels:
            selection = [row for row in rows if predicate(row)]
            groups.append({"attribute": attribute, "group": label, **subgroup_metrics(selection)})
    return groups


@router.get("")
def ai_transparency(user: UserAccount = Depends(require_roles("admin"))):
    try:
        evaluation = json.loads((PROJECT / "evaluation.json").read_text(encoding="utf-8"))
        benchmark = json.loads((PROJECT / "benchmarking" / "reports" / "benchmark_results.json").read_text(encoding="utf-8"))
        shap_rows = []
        with (PROJECT / "explainability" / "top10.csv").open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                shap_rows.append({"feature": row["feature"], "mean_absolute_contribution_pp": float(row["mean_absolute_shap"]) * 100})
        groups = load_subgroups()
    except (OSError, ValueError, KeyError, json.JSONDecodeError, csv.Error) as exc:
        raise HTTPException(503, "Verified internal research transparency artifacts could not be read") from exc
    return {
        "research_only": True,
        "not_clinically_validated": True,
        "cohort": {"patients": evaluation["training_report"]["n"], "events": evaluation["training_report"]["events"], "prediction_horizon_months": 12, "evaluation_design": "5-fold nested out-of-fold internal evaluation", "bootstrap_resamples": 2000, "bootstrap_method": "Patient percentile bootstrap on fixed OOF predictions and censoring weights; refitting uncertainty excluded."},
        "metrics": evaluation["metrics"],
        "benchmarks": benchmark["benchmark_results"],
        "shap": {"method": "Exploratory sampled interventional permutation SHAP", "sampled_records": 50, "unit": "percentage points of 12-month risk", "features": shap_rows, "limitations": "Model behavior only; not causal effects, individual clinical advice, or held-out performance."},
        "subgroups": {"method": "Archived 747 nested out-of-fold risks; IPCW-adjusted sensitivity, specificity, ROC-AUC and Brier; risk threshold 0.20.", "warning_rules": {"patients": 50, "events": 10, "known_controls": 10}, "groups": groups},
        "limitations": ["Internal evaluation over linked-cohort research records only.", "External clinical validation remains pending.", "Current backend clinical inputs are not cutoff-aware and do not satisfy live inference provenance requirements.", "Human review is required before any intervention."],
    }
