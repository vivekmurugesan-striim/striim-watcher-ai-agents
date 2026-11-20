from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Float, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from appdb.db import Base
from appdb.models.mixins import UUIDPrimaryKeyMixin


class AgentRun(Base, UUIDPrimaryKeyMixin):
    """One execution of one agent. ``status`` is one of "running", "success",
    or "error" — set to "running" when dispatched, and updated once the task
    finishes (successfully or not) by the orchestrator, never by the agent
    itself."""

    __tablename__ = "agent_runs"

    agent_id: Mapped[str] = mapped_column(String(36), ForeignKey("agents.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(String(20), default="running")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    tokens_used: Mapped[int | None] = mapped_column(Integer, nullable=True)
    bytes_scanned: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cost_estimate_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
