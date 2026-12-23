"""Score trusted, pre-screened research batches using the frozen pipeline."""

import argparse
from pathlib import Path

import pandas as pd

from src.demo import score_ready


def main():
    parser = argparse.ArgumentParser()
    for arg in ["patients", "labs", "baseline", "models", "output"]:
        parser.add_argument("--" + arg, type=Path, required=True)
    parser.add_argument("--events", type=Path)
    parser.add_argument("--synthetic", action="store_true")
    args = parser.parse_args()
    read = lambda path: pd.read_csv(path, dtype={"member_key": str})
    p = read(args.patients)
    b = read(args.baseline)
    labs = read(args.labs)
    scores, tl, log = score_ready(
        p, labs, b, read(args.events) if args.events else None, args.models,
        mode="simulation" if args.synthetic else "clinical",
    )
    args.output.mkdir(parents=True, exist_ok=False)
    scores["synthetic_only"] = args.synthetic
    scores.to_csv(args.output / "research_scores.csv", index=False)
    tl.to_csv(args.output / "timeline.csv", index=False)
    log.to_csv(args.output / "audit.csv", index=False)
    print(
        "Scored", scores.risk_12m.notna().sum(), "of", len(scores), "research records"
    )


if __name__ == "__main__":
    main()
