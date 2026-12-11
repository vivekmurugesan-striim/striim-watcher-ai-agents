from __future__ import annotations

from datetime import datetime

from connectors.config_validation import InvalidDataSourceConfigError, validate_data_source_config
from connectors.types import DataSourceKind
from pydantic import BaseModel, ConfigDict, model_validator


class DataSourceCreate(BaseModel):
    name: str
    kind: DataSourceKind
    config: dict
    #: BigQuery: the service-account JSON document, pasted as text.
    #: PostgreSQL: the connection password.
    credentials: str
    is_default: bool = False

    @model_validator(mode="after")
    def _validate_config(self) -> DataSourceCreate:
        try:
            validate_data_source_config(self.kind, self.config)
        except InvalidDataSourceConfigError as exc:
            raise ValueError(str(exc)) from exc
        return self


class DataSourceUpdate(BaseModel):
    name: str | None = None
    config: dict | None = None
    credentials: str | None = None  # omit to keep the existing stored credential
    is_default: bool | None = None


class DataSourceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    kind: DataSourceKind
    config: dict
    is_default: bool
    created_at: datetime
    updated_at: datetime


class TestConnectionResult(BaseModel):
    success: bool
    detail: str
    #: How many striim_mon_* tables the connection can see (None when it failed).
    striim_tables: int | None = None


class TablesResponse(BaseModel):
    tables: list[str]
