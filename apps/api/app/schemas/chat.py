from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

ChatScope = Literal["findings", "agents", "pipelines", "resources", "connectors"]


class ChatConversationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    created_at: datetime
    updated_at: datetime


class ChatMessageCreate(BaseModel):
    #: Omit to start a new conversation.
    conversation_id: str | None = None
    question: str = Field(min_length=1, max_length=2000)
    scopes: list[ChatScope] = Field(min_length=1)
    #: A finding this question is specifically about.
    finding_id: str | None = None

    @field_validator("question")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Type a question first.")
        return value.strip()

    @field_validator("scopes")
    @classmethod
    def _dedupe(cls, value: list[ChatScope]) -> list[ChatScope]:
        return list(dict.fromkeys(value))


class ChatMessageRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    conversation_id: str
    question: str
    scopes: list[str]
    finding_id: str | None
    #: The finding's title, when the question was about one (and it still exists).
    finding_title: str | None = None
    answer: str | None
    status: Literal["pending", "answered", "error"]
    error: str | None
    evidence: dict
    cost_estimate_usd: float | None
    created_at: datetime
    answered_at: datetime | None
