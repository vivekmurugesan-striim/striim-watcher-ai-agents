from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class AgentRunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    agent_id: str
    status: str
    started_at: datetime
    finished_at: datetime | None
    tokens_used: int | None
    bytes_scanned: int | None
    cost_estimate_usd: float | None
    error: str | None
