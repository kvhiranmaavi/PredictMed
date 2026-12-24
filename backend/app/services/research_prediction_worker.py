"""Isolated ML worker for verified synthetic fixture replay.

This file is launched only by ResearchPredictionService with the pinned
``.venv-ml`` interpreter. It emits one JSON object on stdout; diagnostics go
to stderr. Subprocess isolation separates dependencies but is not a sandbox.
"""

import argparse
import hashlib
import json
import logging
import math
import sys
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

logger = logging.getLogger("predictmed.research_worker")
EXPECTED_IDS = {f"B{i:03d}" for i in range(12)}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def verify_workspace(workspace: Path) -> None:
    manifest = workspace / "backend_check" / "checksums.txt"
    entries = [line for line in manifest.read_text(encoding="utf-8").splitlines() if line.strip()]
    if len(entries) != 19:
        raise RuntimeError("Research bundle manifest is incomplete")
    for entry in entries:
        expected, separator, relative = entry.partition("  ")
        rel = PurePosixPath(relative)
        if (
            not separator or len(expected) != 64
            or any(char not in "0123456789abcdefABCDEF" for char in expected)
            or rel.is_absolute() or ".." in rel.parts
        ):
            raise RuntimeError("Research bundle manifest is invalid")
        path = workspace.joinpath(*rel.parts)
        if not path.is_file() or sha256(path) != expected.lower():
            raise RuntimeError("Research bundle verification failed")


def verify_metadata(model_dir: Path, metadata: dict) -> None:
    hashes = metadata.get("hashes")
    if not isinstance(hashes, dict) or not hashes:
        raise RuntimeError("Model metadata has no artifact hashes")
    for name, expected in hashes.items():
        if Path(name).name != name or not isinstance(expected, str):
            raise RuntimeError("Model metadata contains an invalid artifact entry")
        path = model_dir / name
        if not path.is_file() or sha256(path) != expected.lower():
            raise RuntimeError("Model artifact verification failed")


def predict(workspace: Path) -> dict:
    # Verify all listed files and model metadata before any joblib deserialization.
    verify_workspace(workspace)
    model_dir = workspace / "reference_run" / "models"
    metadata = json.loads((model_dir / "model_metadata.json").read_text(encoding="utf-8"))
    verify_metadata(model_dir, metadata)

    source_root = workspace
    if not (source_root / "src" / "demo.py").is_file():
        raise RuntimeError("Verified model source is unavailable")
    source_text = str(source_root)
    if source_text not in sys.path:
        sys.path.insert(0, source_text)

    import joblib
    import numpy as np
    import pandas as pd
    from src.layer1.cohort import baseline, require
    from src.layer1.incoming import model_history, prepare, provenance
    from src.layer1.rules import jsn
    from src.layer2.features import forest_input, transform
    from src.layer3.training import predict as predict_risk

    fields = json.loads((model_dir / "selected_features.json").read_text(encoding="utf-8"))
    if not isinstance(fields, list) or len(fields) != 36 or len(set(fields)) != 36:
        raise RuntimeError("Unexpected model feature schema")

    # The full workspace and metadata hashes have passed before loading either artifact.
    preprocessing = joblib.load(model_dir / "preprocessing.joblib")
    forest = joblib.load(model_dir / "rsf_model.joblib")
    if list(forest.feature_names_in_) != fields or len(forest.estimators_) != 200:
        raise RuntimeError("Model feature order or tree count mismatch")

    inputs = workspace / "backend_check" / "input"
    patients = pd.read_csv(inputs / "patients.csv", dtype={"member_key": str})
    labs = pd.read_csv(inputs / "laboratory_results.csv", dtype={"member_key": str})
    raw_baseline = pd.read_csv(inputs / "baseline.csv", dtype={"member_key": str})
    provenance("simulation", patients, labs, raw_baseline)
    require(set(patients.member_key) == EXPECTED_IDS, "Unexpected fixture IDs")
    require(set(raw_baseline.member_key) == EXPECTED_IDS, "Unexpected baseline IDs")

    timeline, members, _audit = prepare(patients, labs, None, mode="simulation")
    if set(members.member_key) != EXPECTED_IDS or not members.eligibility.eq("schedule_ready").all():
        raise RuntimeError("Research fixtures are incomplete or ineligible")

    rows = []
    member_context = []
    for member in members.itertuples(index=False):
        raw = raw_baseline[raw_baseline.member_key == member.member_key]
        require(len(raw) == 1, "Expected one synthetic baseline")
        b = baseline(raw)
        history = model_history(timeline, member)
        first = timeline[
            (timeline.member_key == member.member_key)
            & (timeline.date == pd.Timestamp(member.as_of) - pd.DateOffset(years=1))
        ].iloc[0]
        require(
            b.gender.iloc[0] == first.gender
            and b.age.iloc[0] == first.age
            and abs(float(jsn(b.Cr.iloc[0], first.age, b.gender.iloc[0])) - first.egfr) <= 0.1,
            "Synthetic baseline/history disagreement",
        )
        engineered, _diagnostics = transform(b, history, preprocessing)
        forest_frame = forest_input(engineered, preprocessing, fields, forest)
        risk = float(predict_risk(forest, forest_frame)[0])
        if not math.isfinite(risk) or not 0 <= risk <= 1:
            raise RuntimeError("Model returned an invalid risk")
        rows.append({
            "member_key": member.member_key,
            "eligibility": "research_scored",
            "as_of": pd.Timestamp(member.as_of).date().isoformat(),
            "risk_12m": risk,
            "survival_at_12m": 1.0 - risk,
            "prediction_window": "progression during months (12,24] from enrollment",
            "computed_at": datetime.now(timezone.utc).isoformat(),
            "synthetic_fixture": True,
            "research_only": True,
            "not_clinically_validated": True,
        })
        member_context.append({
            "member_key": member.member_key,
            "eligibility": "research_scored",
            "source_eligibility": str(member.eligibility),
            "as_of": pd.Timestamp(member.as_of).date().isoformat(),
            "event_flags": str(member.event_flags),
            "flags": str(member.flags),
            "sudden_drop_review": bool(member.sudden_drop_review),
            "synthetic_only": True,
        })
    if len(rows) != 12 or {row["member_key"] for row in rows} != EXPECTED_IDS:
        raise RuntimeError("Model did not score all twelve research fixtures")
    visible_timeline = []
    for item in timeline.itertuples(index=False):
        visible_timeline.append({
            "member_key": str(item.member_key),
            "date": pd.Timestamp(item.date).date().isoformat(),
            "egfr": None if pd.isna(item.egfr) else float(item.egfr),
            "g_category": getattr(item, "g_category", None),
            "a_category": getattr(item, "a_category", None),
        })
    return {"predictions": rows, "members": member_context, "timeline": visible_timeline}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", required=True)
    args = parser.parse_args()
    logging.basicConfig(
        level=logging.INFO,
        stream=sys.stderr,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    try:
        result = predict(Path(args.workspace).resolve())
        payload = {
            "status": "ready",
            "predictions": result["predictions"],
            "agent_inputs": {
                "members": result["members"],
                "timeline": result["timeline"],
            },
        }
        print(json.dumps(payload, allow_nan=False))
        return 0
    except Exception:
        logger.exception("Isolated synthetic research replay failed")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
