from __future__ import annotations

from appdb import get_db
from appdb.models import Agent, AgentRun
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.agent_run import AgentRunRead

router = APIRouter(prefix="/agent-runs", tags=["agent-runs"])


@router.get("", response_model=list[AgentRunRead])
async def list_agent_runs(
    agent_key: str | None = Query(default=None),
    status: str | None = Query(default=None),
    limit: int = Query(default=50, le=200),
    db: AsyncSession = Depends(get_db),
) -> list[AgentRun]:
    query = select(AgentRun).order_by(AgentRun.started_at.desc()).limit(limit)
    if agent_key is not None:
        agent = (await db.execute(select(Agent).where(Agent.key == agent_key))).scalar_one_or_none()
        if agent is None:
            return []
        query = query.where(AgentRun.agent_id == agent.id)
    if status is not None:
        query = query.where(AgentRun.status == status)
    return list((await db.execute(query)).scalars())


@router.get("/{run_id}", response_model=AgentRunRead)
async def get_agent_run(run_id: str, db: AsyncSession = Depends(get_db)) -> AgentRun:
    run = await db.get(AgentRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="agent run not found")
    return run
