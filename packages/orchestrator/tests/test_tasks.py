from __future__ import annotations

import pytest
from appdb import async_session_maker, get_settings
from appdb.models import Agent, AgentRun, AIProvider, DataSource, Finding
from appdb.security import encrypt_secret
from sqlalchemy import select
from sqlalchemy.engine import make_url

from orchestrator import tasks
from orchestrator.registry_sync import sync_agents_from_registry

pytestmark = pytest.mark.asyncio


async def _configure_agent(agent_key: str) -> str:
    """Registers `agent_key` (via sync), then points it at a real data source
    (the same Postgres server these tests run against, standing in for a
    warehouse) and a dummy AI provider — returns the agent's id."""
    url = make_url(get_settings().database_url)
    async with async_session_maker() as session:
        data_source = DataSource(
            name=f"ds-for-{agent_key}",
            kind="postgres",
            config={
                "host": url.host,
                "port": url.port or 5432,
                "database": url.database,
                "user": url.username,
                "schema": "public",
            },
            credentials_encrypted=encrypt_secret(url.password or ""),
        )
        provider = AIProvider(
            name=f"provider-for-{agent_key}", kind="anthropic", default_model="claude-test-model"
        )
        session.add_all([data_source, provider])
        await session.flush()

        await sync_agents_from_registry(session)
        agent = (await session.execute(select(Agent).where(Agent.key == agent_key))).scalar_one()
        agent.data_source_id = data_source.id
        agent.ai_provider_id = provider.id
        await session.commit()
        return agent.id


async def _queue_run(agent_id: str) -> str:
    async with async_session_maker() as session:
        run = AgentRun(agent_id=agent_id, status="running")
        session.add(run)
        await session.commit()
        await session.refresh(run)
        return run.id


async def test_run_agent_succeeds_and_persists_a_finding(db_clean: None):
    agent_id = await _configure_agent("test-probe-agent")
    run_id = await _queue_run(agent_id)

    await tasks._run_agent_async(run_id)  # calling the task directly: no broker/worker needed

    async with async_session_maker() as session:
        run = await session.get(AgentRun, run_id)
        assert run is not None
        assert run.status == "success"
        assert run.finished_at is not None

        findings = (
            await session.execute(select(Finding).where(Finding.agent_run_id == run_id))
        ).scalars().all()
    assert len(findings) == 1
    assert findings[0].severity == "info"
    assert "claude-test-model" in findings[0].summary


async def test_run_agent_records_a_failure_without_crashing_the_task(db_clean: None):
    agent_id = await _configure_agent("test-failing-agent")
    run_id = await _queue_run(agent_id)

    await tasks._run_agent_async(run_id)  # must not raise even though the agent itself does

    async with async_session_maker() as session:
        run = await session.get(AgentRun, run_id)
        assert run is not None
        assert run.status == "error"
        assert "deliberate failure" in run.error


async def test_run_agent_fails_cleanly_with_no_data_source_configured(db_clean: None):
    async with async_session_maker() as session:
        await sync_agents_from_registry(session)
        await session.commit()
        agent = (
            await session.execute(select(Agent).where(Agent.key == "test-probe-agent"))
        ).scalar_one()
        run = AgentRun(agent_id=agent.id, status="running")
        session.add(run)
        await session.commit()
        await session.refresh(run)
        run_id = run.id

    await tasks._run_agent_async(run_id)

    async with async_session_maker() as session:
        run = await session.get(AgentRun, run_id)
        assert run is not None
        assert run.status == "error"
        assert "no data source" in run.error
