"""Keeps the ``agents`` table in sync with ``sw_agents.registry`` — called at
API and Celery worker startup (idempotent; safe to call from both, and
repeatedly).

Adding a new agent is: one new module implementing ``BaseAgent``, one
``register()`` call — this function is what turns that into a DB row the
Agents screen can show and schedule, with no manual INSERT required. It only
ever adds rows (or refreshes name/category/default schedule on an existing
one from the current code) — it never deletes a row for an agent that was
removed from the registry, so run history is never orphaned.
"""

from __future__ import annotations

from appdb import async_session_maker
from appdb.models import Agent
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sw_agents.registry import list_agents


async def sync_agents_from_registry(session: AsyncSession | None = None) -> list[Agent]:
    if session is not None:
        return await _sync(session)
    async with async_session_maker() as owned_session:
        synced = await _sync(owned_session)
        await owned_session.commit()
        return synced


async def _sync(session: AsyncSession) -> list[Agent]:
    synced: list[Agent] = []
    for agent_cls in list_agents():
        existing = (
            await session.execute(select(Agent).where(Agent.key == agent_cls.key))
        ).scalar_one_or_none()
        if existing is None:
            existing = Agent(
                key=agent_cls.key,
                name=agent_cls.name,
                category=agent_cls.category,
                schedule_cron=agent_cls.default_schedule_cron,
            )
            session.add(existing)
        else:
            # Code is the source of truth for these three; everything else
            # (enabled, schedule_cron, data source, provider, budget) is a
            # user override that sync must never touch once it exists.
            existing.name = agent_cls.name
            existing.category = agent_cls.category
        synced.append(existing)
    await session.flush()
    return synced
