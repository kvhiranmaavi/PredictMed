"""Read a Stage C patient ledger from the database and run Detection only."""
import argparse
import json
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sqlalchemy.orm import Session
from app.db import engine, require_database_url
from app.services.canonical_store import assess_imported_patient
from agents.detection.integration import DetectionService


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--member-key", required=True)
    parser.add_argument("--as-of", required=True)
    parser.add_argument("--engine", choices=("python", "langgraph"), default="langgraph")
    args = parser.parse_args()
    require_database_url()
    with Session(engine) as session:
        print(json.dumps(assess_imported_patient(
            session, DetectionService(engine=args.engine), member_key=args.member_key,
            as_of_at=args.as_of, request_id=str(uuid.uuid4())), indent=2))


if __name__ == "__main__":
    main()
