#!/bin/sh
set -eu
cd /app/backend
: "${DATABASE_URL:?DATABASE_URL is required}"
: "${JWT_SECRET:?JWT_SECRET is required}"
/opt/backend-venv/bin/python -m alembic upgrade head
/opt/backend-venv/bin/python -m scripts.bootstrap_deployment
exec /opt/backend-venv/bin/python -m uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-10000}" --workers 1
