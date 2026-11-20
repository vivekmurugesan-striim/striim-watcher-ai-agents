from __future__ import annotations

import pytest
from appdb import async_session_maker
from appdb.models import Agent
from sqlalchemy import select

from orchestrator.registry_sync import sync_agents_from_registry

pytestmark = pytest.mark.asyncio


async def test_sync_creates_a_row_per_registered_agent(db_clean: None):
    synced = await sync_agents_from_registry()
    keys = {a.key for a in synced}
    assert "test-probe-agent" in keys
    assert "test-failing-agent" in keys


async def test_sync_is_idempotent_and_preserves_user_overrides(db_clean: None):
    await sync_agents_from_registry()
    async with async_session_maker() as session:
        agent = (await session.execute(select(Agent).where(Agent.key == "test-probe-agent"))).scalar_one()
        agent.enabled = False
        agent.schedule_cron = "0 0 * * *"
        await session.commit()

    await sync_agents_from_registry()  # re-sync must not touch the override

    async with async_session_maker() as session:
        agent = (await session.execute(select(Agent).where(Agent.key == "test-probe-agent"))).scalar_one()
        assert agent.enabled is False
        assert agent.schedule_cron == "0 0 * * *"
