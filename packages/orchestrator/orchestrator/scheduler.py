"""Turns per-agent ``schedule_cron`` strings into actual dispatches.

Celery Beat only knows how to fire fixed-interval or crontab schedules that
are baked into ``beat_schedule`` at process start — it can't read a cron
expression that changes at runtime from a database row. So instead of fighting
that, Beat fires exactly one periodic task (``dispatch_due_agents``, every
``DISPATCH_INTERVAL_SECONDS``) whose body evaluates every enabled agent's own
cron expression against "when did it last actually run" and dispatches the
ones that are due. Editing a schedule in Settings takes effect on the next
dispatch tick — no redeploy, no Beat restart.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

from appdb import async_session_maker
from appdb.models import AgentRun
from appdb.models.agent import Agent
from croniter import croniter
from sqlalchemy import select
from sw_agents.registry import list_agents

from orchestrator.celery_app import celery_app


@celery_app.task(name="orchestrator.dispatch_due_agents")
def dispatch_due_agents() -> int:
    return asyncio.run(_dispatch_due_agents_async())


async def _dispatch_due_agents_async() -> int:
    from orchestrator.tasks import run_agent  # local import: avoids a cycle at module load time

    registered_keys = {cls.key for cls in list_agents()}
    if not registered_keys:
        return 0  # nothing registered yet (true until Phase 3 ships real agents)

    now = datetime.now(UTC)
    dispatched = 0

    async with async_session_maker() as session:
        agents = (
            await session.execute(select(Agent).where(Agent.enabled.is_(True)))
        ).scalars().all()

        for agent in agents:
            if agent.key not in registered_keys:
                continue
            if not croniter.is_valid(agent.schedule_cron):
                continue

            due_since = croniter(agent.schedule_cron, now).get_prev(datetime)
            last_run = (
                await session.execute(
                    select(AgentRun)
                    .where(AgentRun.agent_id == agent.id)
                    .order_by(AgentRun.started_at.desc())
                    .limit(1)
                )
            ).scalars().first()
            if last_run is not None and last_run.started_at >= due_since:
                continue  # already covered this fire time (or a later one)

            run = AgentRun(agent_id=agent.id, status="running")
            session.add(run)
            await session.flush()
            run_id = run.id
            await session.commit()

            run_agent.delay(run_id)
            dispatched += 1

    return dispatched
