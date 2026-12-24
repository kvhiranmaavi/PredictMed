"""Run the pinned Stage C model from database inputs, with no clinical dispatch."""
import argparse, json, subprocess, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sqlalchemy.orm import Session
from app.db import engine, require_database_url
from app.services.research_predictions import dispatch_from_database

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--run-id", required=True)
    for n in ("ml-root", "ml-python", "models"):
        p.add_argument("--"+n, required=True, type=Path)
    p.add_argument("--confirm-synthetic-research", action="store_true")
    a = p.parse_args()
    if not a.confirm_synthetic_research:
        p.error("Explicit synthetic research confirmation required")
    require_database_url()
    try:
        with Session(engine) as session:
            result = dispatch_from_database(session, a.run_id, a.ml_root, a.ml_python,
                                            a.models, confirm_research=True)
        print(json.dumps(result, indent=2))
    except subprocess.CalledProcessError as exc:
        raise SystemExit("ML subprocess failed; no batch persisted. Check locked ML environment.\n"
                         + str(exc.stderr)[-2000:]) from None

if __name__ == "__main__":
    main()
