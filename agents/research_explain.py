"""Seeded permutation Shapley estimates for an isolated fictional research input."""
import math
import random
from statistics import fmean

# Explicit fictional references; not learned from, or selected from, patient data.
DEMO_BASELINE = {"age": 65, "gender": 1, "SBP": 130, "BMI": 24,
                 "Hb": 12, "Alb": 4, "Cr": 1.4, "UPCR": 0.3,
                 "hypertension": 1, "diabetes": 0, "prevalence of CVD": 0,
                 "use of RAASi": 1, "use of CCB": 0, "use of diuretics": 0,
                 "urinary occult blood": 0}
DEMO_HISTORY = [55, 52, 48]
REFERENCES = [
    ({"age": 58, "Cr": 1.2, "UPCR": 0.2, "SBP": 125}, [58, 57, 56]),
    ({"age": 72, "gender": 2, "Cr": 1.7, "UPCR": 0.8, "diabetes": 1}, [44, 42, 37]),
    ({"age": 62, "Cr": 1.5, "UPCR": 0.5, "SBP": 140, "Alb": 3.8}, [51, 47, 42]),
    ({"age": 67, "Cr": 1.3, "UPCR": 0.4, "SBP": 135, "BMI": 27}, [59, 55, 51]),
]


def permutation_shapley(score, target, backgrounds, *, permutations=32, seed=42):
    """Estimate Shapley values of v(S)=mean_b f(target_S, background_not_S).

    Each reference/permutation is a complete telescoping path; additivity is
    checked but does not establish convergence or clinical validity.
    """
    names = list(target)
    if not names or not backgrounds or type(permutations) is not int or permutations < 1:
        raise ValueError("Nonempty features, backgrounds and positive permutation count required")
    if any(set(b) != set(names) for b in backgrounds):
        raise ValueError("Background feature mismatch")
    if any(type(v) not in (float, int) or not math.isfinite(v)
           for row in [target, *backgrounds] for v in row.values()):
        raise ValueError("Finite numeric model features required")
    rng = random.Random(seed)
    cache = {}

    def evaluate(row):
        key = tuple(row[n] for n in names)
        if key not in cache:
            value = score(row)
            if not math.isfinite(value) or not 0 <= value <= 1:
                raise ValueError("Invalid risk probability")
            cache[key] = value
        return cache[key]

    base = fmean(evaluate(b) for b in backgrounds)
    predicted = evaluate(target)
    effects = dict.fromkeys(names, 0.0)
    for _ in range(permutations):
        order = names[:]
        rng.shuffle(order)
        for background in backgrounds:
            row = dict(background)
            previous = evaluate(row)
            for name in order:
                row[name] = target[name]
                current = evaluate(row)
                effects[name] += current - previous
                previous = current
    count = permutations * len(backgrounds)
    effects = {n: v / count for n, v in effects.items()}
    error = predicted - (base + sum(effects.values()))
    if abs(error) > 1e-10:
        raise RuntimeError("Attribution additivity check failed")
    return {"method": "interventional_permutation_shapley_estimate",
            "reference_mean_probability": base, "prediction_probability": predicted,
            "contributions": effects, "additivity_residual": error,
            "permutations": permutations, "reference_count": len(backgrounds),
            "seed": seed, "unique_model_evaluations": len(cache)}


def explain_fictional_demo(model, permutations=32):
    target, filled = model.prepare(DEMO_BASELINE, DEMO_HISTORY)
    refs = [model.prepare(dict(DEMO_BASELINE, **changes), history)[0]
            for changes, history in REFERENCES]
    explanation = permutation_shapley(
        lambda row: model.score_prepared_research(row)["research_risk_12m"],
        target, refs, permutations=permutations)
    ranked = sorted(explanation["contributions"],
                    key=lambda n: (-abs(explanation["contributions"][n]), n))
    explanation["ranked_features"] = ranked
    return {"demo_only": True, "linked_detection_patient": None,
            "baseline": dict(DEMO_BASELINE), "egfr_month_0_6_12": list(DEMO_HISTORY),
            "prepared_features": target, "imputed_fields": filled,
            **model.score_prepared_research(target),
            "reference_origin": "four_explicit_fictional_normalized_examples",
            "reference_prepared_features": refs, "explanation": explanation,
            "limitations": [
                "Permutation approximation, not exact TreeSHAP or the SHAP package.",
                "Synthetic reference mean is not population risk.",
                "Mixing correlated engineered features can create unrealistic combinations.",
                "Contributions are model-sensitivity estimates, not causal or clinical explanations."
            ]}
