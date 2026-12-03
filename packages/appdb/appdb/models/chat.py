from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Index, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from appdb.db import Base
from appdb.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin

#: What a chat question can be about. Each one adds a block of current data
#: to the model's prompt (see ``sw_agents.chat``).
CHAT_SCOPES = ("findings", "agents", "pipelines", "resources", "connectors")


class ChatConversation(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A thread on the Chat screen; ``title`` is its first question."""

    __tablename__ = "chat_conversations"

    title: Mapped[str] = mapped_column(String(200))


class ChatMessage(Base, UUIDPrimaryKeyMixin):
    """One question asked in a conversation and the model's answer. Like a
    finding's follow-up questions, ``status`` is "pending" until a worker
    answers it, then "answered" or "error"."""

    __tablename__ = "chat_messages"
    __table_args__ = (Index("ix_chat_messages_conversation_id", "conversation_id", "created_at"),)

    conversation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("chat_conversations.id", ondelete="CASCADE")
    )
    question: Mapped[str] = mapped_column(Text)
    #: Which of ``CHAT_SCOPES`` the question was asked about.
    scopes: Mapped[list] = mapped_column(JSON, default=list)
    #: An optional finding the question is specifically about; its full
    #: evidence goes into the prompt.
    finding_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("findings.id", ondelete="SET NULL"), nullable=True
    )
    answer: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    evidence: Mapped[dict] = mapped_column(JSON, default=dict)
    cost_estimate_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
