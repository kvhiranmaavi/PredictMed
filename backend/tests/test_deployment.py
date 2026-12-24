import os
from pathlib import Path
import subprocess
import sys

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.db.models import ImportedMember, UserAccount
from app.core.auth import verify_password
from scripts.bootstrap_deployment import provision, seed_demo


def test_bootstrap_idempotent_fictional_data(tmp_path, monkeypatch):
    # SQLite is only an isolated test fixture; deployed application uses PostgreSQL.
    url = f"sqlite:///{tmp_path / 'bootstrap.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    command.upgrade(Config("alembic.ini"), "head")
    engine = create_engine(url)
    factory = sessionmaker(engine, expire_on_commit=False, autoflush=False)
    with factory() as session:
        provision(session, "demo-admin", "test-admin-password", "admin")
        provision(session, "demo-doctor", "test-review-password", "doctor")
        seed_demo(session, "demo-admin")
        seed_demo(session, "demo-admin")
        provision(session, "demo-admin", "changed-admin-password", "admin")
        assert verify_password("test-admin-password", session.get(UserAccount, "demo-admin").password_hash)
        assert sorted(session.scalars(select(ImportedMember.external_member_id))) == [f"DEMO-00{i}" for i in range(1, 5)]
    engine.dispose()


def test_render_postgres_url_normalization():
    env = {**os.environ, "DATABASE_URL": "postgresql://placeholder:placeholder@localhost/example"}
    script = 'import os; import app.core.environment; assert os.environ["DATABASE_URL"].startswith("postgresql+psycopg://")'
    subprocess.run([sys.executable, "-c", script], env=env, check=True)


def test_same_origin_frontend_and_api(monkeypatch):
    build = Path(__file__).resolve().parents[2] / "frontend/PredictMed_Frontend/dist/index.html"
    assert build.is_file()
    env = {**os.environ, "PREDICTMED_SERVE_FRONTEND": "1"}
    script = """
from fastapi.testclient import TestClient
from app.main import app
client = TestClient(app)
root = client.get('/')
assert root.status_code == 200 and 'text/html' in root.headers['content-type']
assert client.get('/api/v1/health').json()['status'] == 'healthy'
asset = client.get('/renal.png')
assert asset.status_code == 200 and 'image/png' in asset.headers['content-type']
"""
    subprocess.run([sys.executable, "-c", script], env=env, check=True)
