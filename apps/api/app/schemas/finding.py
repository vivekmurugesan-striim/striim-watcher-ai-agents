from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

FindingStatus = Literal["new", "ack", "snoozed", "resolved"]
FindingKind = Literal["alert", "insight"]


class FindingRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    agent_id: str
    agent_run_id: str
    severity: str
    kind: FindingKind
    entity_type: str
    entity_name: str
    title: str
    summary: str
    recommended_action: str | None
    evidence: dict
    status: FindingStatus
    occurrence_count: int
    last_seen_at: datetime
    created_at: datetime
    updated_at: datetime


class FindingUpdate(BaseModel):
    status: FindingStatus


class FindingsSummary(BaseModel):
    open_by_severity: dict[str, int]
    open_by_entity_type: dict[str, int]
    open_by_kind: dict[str, int]
    #: agent id -> open findings by severity (agents with none are absent).
    open_by_agent: dict[str, dict[str, int]] = {}


class FindingQuestionCreate(BaseModel):
    question: str = Field(min_length=1, max_length=1000)


class FindingQuestionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    finding_id: str
    question: str
    answer: str | None
    status: Literal["pending", "answered", "error"]
    error: str | None
    evidence: dict
    cost_estimate_usd: float | None
    created_at: datetime
    answered_at: datetime | None
