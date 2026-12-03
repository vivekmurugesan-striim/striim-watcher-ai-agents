from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Index, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from appdb.db import Base
from appdb.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin

#: Statuses that still count as an open issue. A finding a later run detects
#: again is updated in place while it's in one of these; once resolved, a
#: recurrence opens a new finding.
OPEN_FINDING_STATUSES = ("new", "ack", "snoozed")


class Finding(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One issue an agent found — maps directly to ``sw_agents.Finding``, plus
    the ``status`` a human gives it afterward (new/ack/snoozed/resolved).

    A condition that persists across runs stays one row: ``agent_run_id`` is
    the run that first raised it, ``last_seen_at``/``occurrence_count`` track
    every run since that saw it again. Identity is (agent, entity_type,
    entity_name, title) among open findings.
    """

    __tablename__ = "findings"
    __table_args__ = (Index("ix_findings_agent_id_status", "agent_id", "status"),)

    agent_id: Mapped[str] = mapped_column(String(36), ForeignKey("agents.id", ondelete="CASCADE"))
    agent_run_id: Mapped[str] = mapped_column(String(36), ForeignKey("agent_runs.id", ondelete="CASCADE"))
    severity: Mapped[str] = mapped_column(String(20))  # sw_agents.Severity value
    entity_type: Mapped[str] = mapped_column(String(100))
    entity_name: Mapped[str] = mapped_column(String(200))
    title: Mapped[str] = mapped_column(String(500))
    summary: Mapped[str] = mapped_column(Text)
    recommended_action: Mapped[str | None] = mapped_column(Text, nullable=True)
    evidence: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="new")
    #: "alert" (a current condition, auto-resolved once it clears) or
    #: "insight" (an analysis — stays open until a person resolves it).
    kind: Mapped[str] = mapped_column(String(20), default="alert", server_default="alert")
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    occurrence_count: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
