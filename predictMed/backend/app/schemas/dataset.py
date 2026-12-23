from pydantic import BaseModel


class DatasetColumnSummary(BaseModel):
    name: str
    data_type: str
    missing_count: int
    missing_percent: float


class DatasetFileSummary(BaseModel):
    name: str
    format: str
    record_count: int
    columns: list[DatasetColumnSummary]


class DatasetSummary(BaseModel):
    dataset_name: str
    directory_available: bool
    runtime_file_count: int
    files: list[DatasetFileSummary]
    validation_status: str
