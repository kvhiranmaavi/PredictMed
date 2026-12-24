"""Explicit import into an already migrated, configured research database."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sqlalchemy.orm import Session
from app.db import engine, require_database_url
from app.services.canonical_store import import_stage_c


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", required=True, type=Path)
    parser.add_argument("--confirm-synthetic-research", action="store_true")
    args = parser.parse_args()
    if not args.confirm_synthetic_research:
        parser.error("Explicit synthetic research confirmation is required")
    require_database_url()
    with Session(engine) as session:
        print(json.dumps(import_stage_c(session, args.dataset), indent=2))


if __name__ == "__main__":
    main()
