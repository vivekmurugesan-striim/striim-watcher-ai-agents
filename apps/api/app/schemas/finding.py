from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

FindingStatus = Literal["new", "ack", "snoozed", "resolved"]


class FindingRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    agent_run_id: str
    severity: str
    entity_type: str
    entity_name: str
    title: str
    summary: str
    recommended_action: str | None
    evidence: dict
    status: FindingStatus
    created_at: datetime
    updated_at: datetime


class FindingUpdate(BaseModel):
    status: FindingStatus
