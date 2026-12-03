"""A Celery worker process runs each task body in its own ``asyncio.run``
loop. The app DB engine is process-global, so connections pooled by one
task's loop must not be handed to the next task's — this exercises that the
way a worker does: synchronous task calls, back to back, in one process."""

from __future__ import annotations

from appdb import Base, async_session_maker, engine, get_settings
from appdb.models import Agent, AgentRun, AIProvider, DataSource
from appdb.security import encrypt_secret
from sqlalchemy import select
from sqlalchemy.engine import make_url

from orchestrator import tasks
from orchestrator.celery_app import run_async
from orchestrator.registry_sync import sync_agents_from_registry


async def _configure_scripted_agent() -> str:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    url = make_url(get_settings().database_url)
    async with async_session_maker() as session:
        data_source = DataSource(
            name="ds-event-loops",
            kind="postgres",
            config={"host": url.host, "port": url.port or 5432, "database": url.database,
                    "user": url.username, "schema": "public"},
            credentials_encrypted=encrypt_secret(url.password or ""),
        )
        provider = AIProvider(name="provider-event-loops", kind="anthropic", default_model="m")
        session.add_all([data_source, provider])
        await session.flush()
        await sync_agents_from_registry(session)
        agent = (await session.execute(select(Agent).where(Agent.key == "test-scripted-agent"))).scalar_one()
        agent.data_source_id, agent.ai_provider_id = data_source.id, provider.id
        await session.commit()
        return agent.id


async def _queue_run(agent_id: str) -> str:
    async with async_session_maker() as session:
        run = AgentRun(agent_id=agent_id, status="running")
        session.add(run)
        await session.commit()
        return run.id


async def _run_status(run_id: str) -> tuple[str, str | None]:
    async with async_session_maker() as session:
        run = await session.get(AgentRun, run_id)
        assert run is not None
        return run.status, run.error


async def _cleanup() -> None:
    async with async_session_maker() as session:
        for table in reversed(Base.metadata.sorted_tables):
            await session.execute(table.delete())
        await session.commit()


def test_back_to_back_tasks_each_get_a_working_connection():
    # Earlier async tests ran on pytest-asyncio's own loops; start from an empty pool.
    engine.sync_engine.dispose(close=False)
    agent_id = run_async(_configure_scripted_agent())
    try:
        for _ in range(3):
            run_id = run_async(_queue_run(agent_id))
            tasks.run_agent(run_id)  # the Celery task itself, not its coroutine
            assert run_async(_run_status(run_id)) == ("success", None)
    finally:
        run_async(_cleanup())
