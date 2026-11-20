from __future__ import annotations

import pytest
from appdb import async_session_maker
from appdb.models import Agent, AgentRun
from orchestrator import scheduler, tasks
from orchestrator.registry_sync import sync_agents_from_registry
from sqlalchemy import select

pytestmark = pytest.mark.asyncio


@pytest.fixture
def no_broker(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """dispatch_due_agents calls run_agent.delay(...) — stub it so these tests
    need no real Celery broker, and so dispatches can be inspected directly."""
    calls: list[str] = []
    monkeypatch.setattr(tasks.run_agent, "delay", lambda run_id: calls.append(run_id))
    return calls


async def test_dispatches_every_enabled_registered_agent_with_no_prior_run(
    db_clean: None, no_broker: list[str]
):
    async with async_session_maker() as session:
        await sync_agents_from_registry(session)
        await session.commit()

    dispatched = await scheduler._dispatch_due_agents_async()

    assert dispatched == 2  # both test agents from conftest, enabled by default
    assert len(no_broker) == 2
    async with async_session_maker() as session:
        runs = (await session.execute(select(AgentRun))).scalars().all()
    assert len(runs) == 2


async def test_does_not_redispatch_within_the_same_cron_window(db_clean: None, no_broker: list[str]):
    async with async_session_maker() as session:
        await sync_agents_from_registry(session)
        await session.commit()

    first_pass = await scheduler._dispatch_due_agents_async()
    assert first_pass == 2

    second_pass = await scheduler._dispatch_due_agents_async()
    assert second_pass == 0  # same */5 * * * * window as the first pass


async def test_skips_disabled_agents(db_clean: None, no_broker: list[str]):
    async with async_session_maker() as session:
        await sync_agents_from_registry(session)
        agent = (
            await session.execute(select(Agent).where(Agent.key == "test-probe-agent"))
        ).scalar_one()
        agent.enabled = False
        await session.commit()

    dispatched = await scheduler._dispatch_due_agents_async()

    assert dispatched == 1  # only the still-enabled failing-agent
    async with async_session_maker() as session:
        probe_runs = (
            await session.execute(
                select(AgentRun).join(Agent).where(Agent.key == "test-probe-agent")
            )
        ).scalars().all()
    assert probe_runs == []


async def test_returns_zero_when_nothing_is_registered(db_clean: None, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(scheduler, "list_agents", list)
    assert await scheduler._dispatch_due_agents_async() == 0
