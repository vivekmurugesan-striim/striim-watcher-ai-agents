from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Index, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from appdb.db import Base
from appdb.models.mixins import UUIDPrimaryKeyMixin


class FindingQuestion(Base, UUIDPrimaryKeyMixin):
    """A follow-up question an operator asked about a finding, and the
    answer a model worked out (with the warehouse queries behind it).
    ``status`` is "pending" until a worker answers it, then "answered" or
    "error"."""

    __tablename__ = "finding_questions"
    __table_args__ = (Index("ix_finding_questions_finding_id", "finding_id", "created_at"),)

    finding_id: Mapped[str] = mapped_column(String(36), ForeignKey("findings.id", ondelete="CASCADE"))
    question: Mapped[str] = mapped_column(Text)
    answer: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    evidence: Mapped[dict] = mapped_column(JSON, default=dict)
    cost_estimate_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
