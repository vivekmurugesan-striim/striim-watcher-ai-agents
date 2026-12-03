from __future__ import annotations

from datetime import datetime
from typing import Any

from croniter import croniter
from pydantic import BaseModel, ConfigDict, field_validator


def _validate_cron(value: str) -> str:
    if not croniter.is_valid(value):
        raise ValueError(f"{value!r} is not a valid cron expression (e.g. '*/5 * * * *')")
    return value


class AgentParameter(BaseModel):
    name: str
    default: Any
    description: str


class AgentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    key: str
    name: str
    category: str
    enabled: bool
    schedule_cron: str
    data_source_id: str | None
    ai_provider_id: str | None
    model: str | None
    budget_usd: float | None
    params: dict
    #: Whether a class with this ``key`` is currently registered in
    #: sw_agents.registry — a row can exist (run history, config) for an
    #: agent that was since removed from the codebase.
    is_registered: bool
    #: What the agent does, from its class in code (empty when not registered).
    description: str = ""
    how_it_works: list[str] = []
    reads_tables: list[str] = []
    ai_usage: str = ""
    parameters: list[AgentParameter] = []
    #: Also runs, outside its schedule, when other agents open new alerts.
    trigger_on_new_findings: bool = False
    #: When the schedule next fires (UTC); None if disabled or not registered.
    next_run_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class AgentUpdate(BaseModel):
    enabled: bool | None = None
    schedule_cron: str | None = None
    data_source_id: str | None = None
    ai_provider_id: str | None = None
    model: str | None = None
    budget_usd: float | None = None
    params: dict | None = None

    @field_validator("schedule_cron")
    @classmethod
    def _check_cron(cls, value: str | None) -> str | None:
        return _validate_cron(value) if value is not None else None
