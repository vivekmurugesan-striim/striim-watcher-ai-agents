from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from appdb import get_db
from appdb.models import Agent, AgentRun, AIProvider, DataSource
from croniter import croniter
from fastapi import APIRouter, Depends, HTTPException
from orchestrator.tasks import run_agent as run_agent_task
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sw_agents.registry import list_agents

from app.schemas.agent import AgentParameter, AgentRead, AgentUpdate
from app.schemas.agent_run import AgentRunRead

router = APIRouter(tags=["agents"])


def _registered_keys() -> set[str]:
    return {cls.key for cls in list_agents()}


def _docs(key: str) -> dict[str, Any]:
    cls = next((c for c in list_agents() if c.key == key), None)
    if cls is None:
        return {}
    return {
        "description": cls.description,
        "how_it_works": list(cls.how_it_works),
        "reads_tables": list(cls.reads_tables),
        "ai_usage": cls.ai_usage,
        "parameters": [
            AgentParameter(name=p.name, default=p.default, description=p.description) for p in cls.parameters
        ],
        "trigger_on_new_findings": cls.trigger_on_new_findings,
    }


def _next_run_at(agent: Agent, is_registered: bool) -> datetime | None:
    """The schedule's next fire time (the scheduler evaluates cron in UTC);
    None when the agent won't run on its own."""
    if not (agent.enabled and is_registered and croniter.is_valid(agent.schedule_cron)):
        return None
    return croniter(agent.schedule_cron, datetime.now(UTC)).get_next(datetime)


def _to_read(agent: Agent, registered_keys: set[str]) -> AgentRead:
    is_registered = agent.key in registered_keys
    return AgentRead(
        **_docs(agent.key),
        id=agent.id,
        key=agent.key,
        name=agent.name,
        category=agent.category,
        enabled=agent.enabled,
        schedule_cron=agent.schedule_cron,
        data_source_id=agent.data_source_id,
        ai_provider_id=agent.ai_provider_id,
        model=agent.model,
        budget_usd=agent.budget_usd,
        params=agent.params,
        is_registered=is_registered,
        next_run_at=_next_run_at(agent, is_registered),
        created_at=agent.created_at,
        updated_at=agent.updated_at,
    )


async def _get_or_404(db: AsyncSession, key: str) -> Agent:
    agent = (await db.execute(select(Agent).where(Agent.key == key))).scalar_one_or_none()
    if agent is None:
        raise HTTPException(status_code=404, detail="agent not found")
    return agent


@router.get("/agents", response_model=list[AgentRead])
async def list_agents_route(db: AsyncSession = Depends(get_db)) -> list[AgentRead]:
    registered = _registered_keys()
    result = await db.execute(select(Agent).order_by(Agent.name))
    return [_to_read(a, registered) for a in result.scalars()]


@router.get("/agents/{key}", response_model=AgentRead)
async def get_agent_route(key: str, db: AsyncSession = Depends(get_db)) -> AgentRead:
    agent = await _get_or_404(db, key)
    return _to_read(agent, _registered_keys())


@router.patch("/agents/{key}", response_model=AgentRead)
async def update_agent_route(
    key: str, payload: AgentUpdate, db: AsyncSession = Depends(get_db)
) -> AgentRead:
    agent = await _get_or_404(db, key)

    if payload.data_source_id is not None and await db.get(DataSource, payload.data_source_id) is None:
        raise HTTPException(status_code=422, detail="data_source_id does not refer to an existing data source")
    if payload.ai_provider_id is not None and await db.get(AIProvider, payload.ai_provider_id) is None:
        raise HTTPException(status_code=422, detail="ai_provider_id does not refer to an existing AI provider")

    for field in ("enabled", "schedule_cron", "data_source_id", "ai_provider_id", "model", "budget_usd", "params"):
        value = getattr(payload, field)
        if value is not None:
            setattr(agent, field, value)

    await db.commit()
    await db.refresh(agent)
    return _to_read(agent, _registered_keys())


@router.post("/agents/{key}/run", response_model=AgentRunRead, status_code=202)
async def run_agent_route(key: str, db: AsyncSession = Depends(get_db)) -> AgentRun:
    agent = await _get_or_404(db, key)
    if key not in _registered_keys():
        raise HTTPException(status_code=409, detail=f"agent {key!r} is not currently registered in code")

    run = AgentRun(agent_id=agent.id, status="running")
    db.add(run)
    await db.commit()
    await db.refresh(run)

    run_agent_task.delay(run.id, "manual")
    return run
