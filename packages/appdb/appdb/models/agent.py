from __future__ import annotations

from sqlalchemy import JSON, Boolean, Float, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from appdb.db import Base
from appdb.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class Agent(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Per-agent configuration, editable from Settings without a redeploy.

    One row per class registered in ``sw_agents.registry`` — kept in sync by
    ``sync_agents_from_registry`` (called at API/worker startup), which
    inserts a row for any agent the registry knows about but the table
    doesn't yet, seeded from that class's own ``name``/``category``/
    ``default_schedule_cron``. Nothing here deletes a row for an agent that
    was removed from the registry, so a run history is never orphaned.
    """

    __tablename__ = "agents"

    key: Mapped[str] = mapped_column(String(100), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(100))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    schedule_cron: Mapped[str] = mapped_column(String(100))

    #: Which warehouse to run against; falls back to the default data source if unset.
    data_source_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("data_sources.id", ondelete="SET NULL"), nullable=True
    )
    #: Which LLM provider to use; an agent with no provider configured can't run yet.
    ai_provider_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("ai_providers.id", ondelete="SET NULL"), nullable=True
    )
    #: Overrides the provider's own default_model when set.
    model: Mapped[str | None] = mapped_column(String(200), nullable=True)
    budget_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    params: Mapped[dict] = mapped_column(JSON, default=dict)
