from __future__ import annotations

from datetime import datetime

from connectors.types import DataSourceKind
from pydantic import BaseModel, ConfigDict


class DataSourceCreate(BaseModel):
    name: str
    kind: DataSourceKind
    config: dict
    #: BigQuery: the service-account JSON document, pasted as text.
    #: PostgreSQL: the connection password.
    credentials: str
    is_default: bool = False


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


class TablesResponse(BaseModel):
    tables: list[str]
