
"""Read-only metadata summaries for the documented clinical predictor tables."""

from functools import lru_cache

import pandas as pd

from app.core.config import DATASET_DIR

RUNTIME_FILES = ("clinical/baseline.csv", "clinical/history.csv")


class DatasetServiceError(RuntimeError):
    """Raised when an approved runtime table is missing or invalid."""


@lru_cache(maxsize=1)
def get_dataset_summary() -> dict:
    if not DATASET_DIR.is_dir():
        raise DatasetServiceError("Configured dataset directory is unavailable")

    tables = []
    for relative_name in RUNTIME_FILES:
        file_path = DATASET_DIR / relative_name
        if not file_path.is_file():
            raise DatasetServiceError(f"Required runtime dataset file is missing: {relative_name}")
        try:
            frame = pd.read_csv(file_path)
        except (OSError, UnicodeError, pd.errors.ParserError, ValueError) as exc:
            raise DatasetServiceError(f"Could not read runtime dataset file: {relative_name}") from exc

        tables.append(
            {
                "name": relative_name,
                "format": "csv",
                "record_count": int(len(frame)),
                "columns": [
                    {
                        "name": str(column),
                        "data_type": str(frame[column].dtype),
                        "missing_count": int(frame[column].isna().sum()),
                        "missing_percent": round(float(frame[column].isna().mean() * 100), 2),
                    }
                    for column in frame.columns
                ],
            }
        )

    return {
        "dataset_name": DATASET_DIR.name,
        "directory_available": True,
        "runtime_file_count": len(tables),
        "files": tables,
        "validation_status": "not_run",
    }
