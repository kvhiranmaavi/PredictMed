from pathlib import Path

from app.core.config import (
    DATASET_DIR,
    DATASET_README_PATH,
    DATASET_VALIDATOR_PATH,
    MANIFEST_PATH,
    PROJECT_ROOT,
    SCHEMA_PATH,
    is_dataset_available,
    missing_dataset_files,
)


def test_dataset_paths_resolve_from_project_root() -> None:
    assert PROJECT_ROOT == Path(__file__).resolve().parents[2]
    assert DATASET_DIR == PROJECT_ROOT / "datasets" / "PredictMed_Dataset"
    assert MANIFEST_PATH == DATASET_DIR / "manifest.json"
    assert SCHEMA_PATH == DATASET_DIR / "schema.csv"
    assert DATASET_README_PATH == DATASET_DIR / "README.md"
    assert DATASET_VALIDATOR_PATH == DATASET_DIR / "validate.py"


def test_structured_dataset_directory_and_required_files_exist() -> None:
    assert is_dataset_available()
    assert missing_dataset_files() == ()


def test_dataset_directory_is_readable() -> None:
    assert next(DATASET_DIR.iterdir(), None) is not None
