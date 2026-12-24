FROM node:22-bookworm-slim AS frontend
WORKDIR /src
COPY frontend/PredictMed_Frontend/package*.json ./frontend/PredictMed_Frontend/
RUN cd frontend/PredictMed_Frontend && npm ci
COPY frontend/PredictMed_Frontend ./frontend/PredictMed_Frontend
COPY backend/app/predictmed-ai-assistant ./backend/app/predictmed-ai-assistant
RUN cd frontend/PredictMed_Frontend && npm run build

FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    PREDICTMED_SERVE_FRONTEND=1 PREDICTMED_DISABLE_PUBLIC_REGISTRATION=1 \
    OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
WORKDIR /app
COPY backend/requirements.txt /tmp/backend-requirements.txt
COPY models/ml-verification-workspace/backend_check/requirements.txt /tmp/ml-requirements.txt
RUN python -m venv /opt/backend-venv && /opt/backend-venv/bin/pip install -r /tmp/backend-requirements.txt
RUN python -m venv /app/models/ml-verification-workspace/.venv-ml && \
    /app/models/ml-verification-workspace/.venv-ml/bin/pip install -r /tmp/ml-requirements.txt
COPY backend ./backend
COPY models ./models
COPY --from=frontend /src/frontend/PredictMed_Frontend/dist ./frontend/PredictMed_Frontend/dist
COPY deploy/start.sh /app/deploy/start.sh
RUN chmod 755 /app/deploy/start.sh
EXPOSE 10000
ENTRYPOINT ["/app/deploy/start.sh"]
