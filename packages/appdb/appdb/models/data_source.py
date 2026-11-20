from __future__ import annotations

from sqlalchemy import JSON, Boolean, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from appdb.db import Base
from appdb.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class DataSource(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A configured, read-only connection to a StriimWatcher monitoring warehouse.

    ``credentials_encrypted`` holds whatever the adapter needs to authenticate —
    a BigQuery service-account JSON document, or a PostgreSQL password — encrypted
    with :func:`appdb.security.encrypt_secret`. It is never serialized back to
    the API; reads only ever report whether a credential is set.
    """

    __tablename__ = "data_sources"

    name: Mapped[str] = mapped_column(String(200), unique=True)
    kind: Mapped[str] = mapped_column(String(20))  # connectors.types.DataSourceKind value
    config: Mapped[dict] = mapped_column(JSON, default=dict)
    credentials_encrypted: Mapped[str] = mapped_column(Text)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
