from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

FindingStatus = Literal["new", "ack", "snoozed", "resolved"]


class FindingRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    agent_id: str
    agent_run_id: str
    severity: str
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
