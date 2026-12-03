from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from appdb import async_session_maker
from appdb.models import Agent, AgentRun
from sqlalchemy import select

from orchestrator import scheduler, tasks
from orchestrator.registry_sync import sync_agents_from_registry

pytestmark = pytest.mark.asyncio


@pytest.fixture
def no_broker(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """dispatch_due_agents calls run_agent.delay(...) — stub it so these tests
    need no real Celery broker, and so dispatches can be inspected directly."""
    calls: list[str] = []
    monkeypatch.setattr(tasks.run_agent, "delay", lambda run_id: calls.append(run_id))
    return calls


#: Real built-in agents (e.g. resource-health) are registered process-wide
#: too — assertions below count only these two test agents' own runs, so
#: they stay correct regardless of what else is registered in this process.
_TEST_AGENT_KEYS = ["test-probe-agent", "test-failing-agent"]


async def _test_agent_run_count() -> int:
    async with async_session_maker() as session:
        runs = (
            await session.execute(
                select(AgentRun).join(Agent).where(Agent.key.in_(_TEST_AGENT_KEYS))
            )
        ).scalars().all()
    return len(runs)


async def test_dispatches_every_enabled_registered_agent_with_no_prior_run(
    db_clean: None, no_broker: list[str]
):
    async with async_session_maker() as session:
        await sync_agents_from_registry(session)
        await session.commit()

    await scheduler._dispatch_due_agents_async()

    assert await _test_agent_run_count() == 2  # both test agents from conftest, enabled by default


async def test_does_not_redispatch_within_the_same_cron_window(db_clean: None, no_broker: list[str]):
    async with async_session_maker() as session:
        await sync_agents_from_registry(session)
        await session.commit()

    await scheduler._dispatch_due_agents_async()
    assert await _test_agent_run_count() == 2

    await scheduler._dispatch_due_agents_async()
    assert await _test_agent_run_count() == 2  # unchanged: same */5 * * * * window as the first pass


async def test_skips_disabled_agents(db_clean: None, no_broker: list[str]):
    async with async_session_maker() as session:
        await sync_agents_from_registry(session)
        agent = (
            await session.execute(select(Agent).where(Agent.key == "test-probe-agent"))
        ).scalar_one()
        agent.enabled = False
        await session.commit()

    await scheduler._dispatch_due_agents_async()

    async with async_session_maker() as session:
        probe_runs = (
            await session.execute(
                select(AgentRun).join(Agent).where(Agent.key == "test-probe-agent")
            )
        ).scalars().all()
    assert probe_runs == []

    async with async_session_maker() as session:
        failing_runs = (
            await session.execute(
                select(AgentRun).join(Agent).where(Agent.key == "test-failing-agent")
            )
        ).scalars().all()
    assert len(failing_runs) == 1  # the still-enabled one did get dispatched


async def test_returns_zero_when_nothing_is_registered(db_clean: None, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(scheduler, "list_agents", list)
    assert await scheduler._dispatch_due_agents_async() == 0


async def test_marks_runs_abandoned_mid_flight_as_failed(db_clean: None, no_broker: list[str]):
    async with async_session_maker() as session:
        await sync_agents_from_registry(session)
        agent = (await session.execute(select(Agent).where(Agent.key == "test-probe-agent"))).scalar_one()
        now = datetime.now(UTC)
        abandoned = AgentRun(agent_id=agent.id, status="running", started_at=now - timedelta(hours=3))
        in_flight = AgentRun(agent_id=agent.id, status="running", started_at=now - timedelta(minutes=2))
        finished = AgentRun(
            agent_id=agent.id, status="success", started_at=now - timedelta(hours=4), finished_at=now
        )
        session.add_all([abandoned, in_flight, finished])
        await session.commit()
        ids = (abandoned.id, in_flight.id, finished.id)

    await scheduler._dispatch_due_agents_async()

    async with async_session_maker() as session:
        abandoned_row, in_flight_row, finished_row = [await session.get(AgentRun, i) for i in ids]
    assert abandoned_row is not None and abandoned_row.status == "error"
    assert abandoned_row.finished_at is not None and "abandoned" in (abandoned_row.error or "")
    assert in_flight_row is not None and in_flight_row.status == "running"  # may still be working
    assert finished_row is not None and finished_row.status == "success"
