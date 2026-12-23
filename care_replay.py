"""Run the linked synthetic replay with the frozen model and draft agents."""
import json
from pathlib import Path
import sys
import pandas as pd
from explainability.explain import permutation_shap
from src.demo import score_ready
from src.layer3.training import predict
from predictmed_agents.__main__ import run


def replay(sim, out):
    patients = sim / "replay/patients.csv"
    captured = {}

    def capture(key, inputs, diagnostics, forest):
        captured[key] = (inputs, diagnostics, forest)

    scores, timeline, audit = score_ready(
        pd.read_csv(patients), pd.read_csv(sim / "replay/laboratory_results.csv"),
        pd.read_csv(sim / "model_input/baseline.csv"), None,
        Path("reference_run/models"), mode="simulation", on_scored=capture)
    scores["synthetic_only"] = True
    date, = pd.to_datetime(scores.as_of).dt.date.unique()
    evidence = {}
    if captured:
        background = pd.concat([v[0] for v in captured.values()])
        forest = next(iter(captured.values()))[2]

        def score(rows):
            return predict(forest, pd.DataFrame(rows, columns=background.columns))

        base = float(score(background.values).mean())
        for key, (inputs, diagnostics, _) in captured.items():
            item = dict(member_key=key, as_of=str(date), synthetic_only=True)
            slope = diagnostics.lmm_slope_year.iloc[0]
            if pd.notna(slope):
                item["lmm_slope_year"] = float(slope)
            if len(background) > 1:
                row = inputs.values[0]
                phi = permutation_shap(row, background.values, score)
                item["shap"] = dict(
                    member_key=key, predicted_risk=float(score(inputs.values)[0]),
                    reference_probability=base, background="scored synthetic replay",
                    contributions=[dict(feature=f, contribution=float(c))
                                   for f, c in zip(inputs.columns, phi)])
            evidence[key] = item

    out.mkdir(parents=True, exist_ok=False)
    scores.to_csv(out / "research_scores.csv", index=False)
    timeline.to_csv(out / "timeline.csv", index=False)
    audit.to_csv(out / "audit.csv", index=False)
    path = out / "evidence.json"
    path.write_text(json.dumps(evidence, indent=2, allow_nan=False))
    result = run(out, patients, sim / "nurse_capacity.csv", str(date), evidence=path)
    (out / "draft.json").write_text(json.dumps(result, indent=2, allow_nan=False))
    print({k:len(v) for k,v in result["queue"].items() if isinstance(v,list)})
    print(result["summaries"][0]["summary"])


if __name__ == "__main__":
    replay(Path(sys.argv[1]), Path(sys.argv[2]))
