from fastapi.testclient import TestClient

from app.api.datasets import dataset_summary
from app.main import app
from app.services.dataset_service import DatasetServiceError, get_dataset_summary

client = TestClient(app)


def test_summary_lists_only_documented_runtime_predictor_tables() -> None:
    summary = get_dataset_summary()
    assert summary["runtime_file_count"] == 2
    assert [item["name"] for item in summary["files"]] == [
        "clinical/baseline.csv",
        "clinical/history.csv",
    ]
    assert summary["files"][0]["record_count"] == 747
    assert summary["files"][1]["record_count"] == 2241
    assert "member_key" in [column["name"] for column in summary["files"][0]["columns"]]


def test_dataset_summary_api_returns_metadata_without_absolute_paths() -> None:
    response = client.get("/api/v1/datasets/summary")
    assert response.status_code == 200
    body = response.json()
    assert body["dataset_name"] == "PredictMed_Dataset"
    assert body["directory_available"] is True
    serialized = response.text
    assert "C:\\572" not in serialized
    assert "member_key" in serialized


def test_service_rejects_missing_runtime_file(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr("app.services.dataset_service.DATASET_DIR", tmp_path)
    get_dataset_summary.cache_clear()
    try:
        try:
            get_dataset_summary()
        except DatasetServiceError as exc:
            assert "missing" in str(exc)
        else:
            raise AssertionError("Expected missing runtime file to fail")
    finally:
        get_dataset_summary.cache_clear()


def test_route_maps_service_errors_to_503(monkeypatch) -> None:
    def fail():
        raise DatasetServiceError("dataset unavailable")

    monkeypatch.setattr("app.api.datasets.get_dataset_summary", fail)
    try:
        dataset_summary()
    except Exception as exc:
        assert getattr(exc, "status_code", None) == 503
    else:
        raise AssertionError("Expected route to raise HTTP 503")
