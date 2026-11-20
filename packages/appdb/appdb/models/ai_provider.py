from __future__ import annotations

from sqlalchemy import Boolean, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from appdb.db import Base
from appdb.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class AIProvider(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A configured LLM provider agents can be pointed at.

    ``api_key_encrypted`` is encrypted the same way as a data source's
    credentials (:func:`appdb.security.encrypt_secret`) and, unlike a data
    source, read back as a masked suffix (:func:`appdb.security.mask_secret`)
    rather than omitted entirely — so the UI can show "key ending in ...ab12"
    without ever re-displaying the real value.
    """

    __tablename__ = "ai_providers"

    name: Mapped[str] = mapped_column(String(200), unique=True)
    kind: Mapped[str] = mapped_column(String(20))  # modelrouter.types.ProviderKind value
    default_model: Mapped[str] = mapped_column(String(200))
    base_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    api_key_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
