from __future__ import annotations

from sqlalchemy import JSON, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from appdb.db import Base
from appdb.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class Finding(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One thing an agent run produced — maps directly to ``sw_agents.Finding``,
    plus the ``status`` a human gives it afterward (new/ack/snoozed/resolved)."""

    __tablename__ = "findings"

    agent_run_id: Mapped[str] = mapped_column(String(36), ForeignKey("agent_runs.id", ondelete="CASCADE"))
    severity: Mapped[str] = mapped_column(String(20))  # sw_agents.Severity value
    entity_type: Mapped[str] = mapped_column(String(100))
    entity_name: Mapped[str] = mapped_column(String(200))
    title: Mapped[str] = mapped_column(String(500))
    summary: Mapped[str] = mapped_column(Text)
    recommended_action: Mapped[str | None] = mapped_column(Text, nullable=True)
    evidence: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="new")
