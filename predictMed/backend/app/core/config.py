
from pathlib import Path


# config.py is located at <project>/backend/app/core/config.py.
PROJECT_ROOT = Path(__file__).resolve().parents[3]
DATASET_DIR = PROJECT_ROOT / "datasets" / "PredictMed_Dataset"
MANIFEST_PATH = DATASET_DIR / "manifest.json"
SCHEMA_PATH = DATASET_DIR / "schema.csv"
DATASET_README_PATH = DATASET_DIR / "README.md"
DATASET_VALIDATOR_PATH = DATASET_DIR / "validate.py"
MODEL_DIR = PROJECT_ROOT / "models"


def is_dataset_available() -> bool:
    """Return whether the structured dataset directory exists."""
    return DATASET_DIR.is_dir()


def missing_dataset_files() -> tuple[Path, ...]:
    """Return required dataset metadata files that are not regular files."""
    required_files = (
        MANIFEST_PATH,
        SCHEMA_PATH,
        DATASET_README_PATH,
        DATASET_VALIDATOR_PATH,
    )
    return tuple(path for path in required_files if not path.is_file())
