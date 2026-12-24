"""Explicitly import the locked Stage C runtime and model-native files."""
import argparse, json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sqlalchemy.orm import Session
from app.db import engine, require_database_url
from app.services.research_predictions import import_runtime

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--dataset", required=True, type=Path)
    p.add_argument("--confirm-synthetic-research", action="store_true")
    a = p.parse_args()
    if not a.confirm_synthetic_research:
        p.error("Explicit synthetic research confirmation required")
    require_database_url()
    with Session(engine) as session:
        print(json.dumps(import_runtime(session, a.dataset), indent=2))

if __name__ == "__main__":
    main()
