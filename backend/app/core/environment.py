"""Load the backend's local configuration, independently of the working directory."""
from pathlib import Path
from dotenv import load_dotenv

BACKEND_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(BACKEND_ROOT / ".env", override=False)

# Managed PostgreSQL providers often return the generic postgres URL.
# SQLAlchemy must use our installed psycopg v3 driver, not psycopg2.
import os
_url = os.environ.get("DATABASE_URL", "")
if _url.startswith("postgres://"):
    os.environ["DATABASE_URL"] = "postgresql+psycopg://" + _url[len("postgres://"):]
elif _url.startswith("postgresql://"):
    os.environ["DATABASE_URL"] = "postgresql+psycopg://" + _url[len("postgresql://"):]
