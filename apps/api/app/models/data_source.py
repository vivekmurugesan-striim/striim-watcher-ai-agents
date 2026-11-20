from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class DataSource(Base):
    """A configured, read-only connection to a StriimWatcher monitoring warehouse.

    ``credentials_encrypted`` holds whatever the adapter needs to authenticate —
    a BigQuery service-account JSON document, or a PostgreSQL password — encrypted
    with :func:`app.core.security.encrypt_secret`. It is never serialized back to
    the API; reads only ever report whether a credential is set.
    """

    __tablename__ = "data_sources"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    name: Mapped[str] = mapped_column(String(200), unique=True)
    kind: Mapped[str] = mapped_column(String(20))  # connectors.types.DataSourceKind value
    config: Mapped[dict] = mapped_column(JSON, default=dict)
    credentials_encrypted: Mapped[str] = mapped_column(Text)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
