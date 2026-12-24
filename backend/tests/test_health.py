from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_root_returns_200() -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert response.json()["project"] == "PredictMed"


def test_health_returns_200_and_healthy_status() -> None:
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json()["status"] == "healthy"


def test_openapi_schema_is_accessible() -> None:
    response = client.get("/openapi.json")
    assert response.status_code == 200
    assert response.json()["info"]["title"] == "PredictMed API"


def test_invalid_endpoint_returns_404() -> None:
    response = client.get("/api/v1/does-not-exist")
    assert response.status_code == 404
