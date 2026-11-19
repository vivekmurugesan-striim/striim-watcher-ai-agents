from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel


class DataSourceKind(StrEnum):
    BIGQUERY = "bigquery"
    POSTGRES = "postgres"


class QueryResult(BaseModel):
    """Normalized result shape returned by every adapter, regardless of warehouse dialect."""

    columns: list[str]
    rows: list[dict]
    row_count: int
    bytes_scanned: int | None = None
    duration_ms: int
