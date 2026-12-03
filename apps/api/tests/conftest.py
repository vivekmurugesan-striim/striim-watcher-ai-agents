from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from appdb import Base, async_session_maker, engine
from connectors.builtin import register_builtin_adapters
from httpx import ASGITransport, AsyncClient
from orchestrator.registry_sync import sync_agents_from_registry
from sw_agents.base import AgentContext, BaseAgent, Finding, ParamDoc, Severity
from sw_agents.registry import register

from app.main import app

# httpx's ASGITransport doesn't run the app's lifespan (where this normally
# happens), so the adapter registry would otherwise stay empty for every test.
register_builtin_adapters()


class APITestAgent(BaseAgent):
    """Registered once so /agents tests have a real row to exercise — never
    one of the Phase 3/4 business agents, just enough to prove the API path."""

    key = "api-test-agent"
    name = "API Test Agent"
    category = "test"
    default_schedule_cron = "*/5 * * * *"
    description = "Files one info finding."
    how_it_works = ("Returns a fixed finding.",)
    reads_tables = ("nothing",)
    ai_usage = "None."
    parameters = (ParamDoc("threshold", 5, "Unused."),)

    async def run(self, ctx: AgentContext) -> list[Finding]:
        return [Finding(severity=Severity.INFO, entity_type="test", entity_name="x", title="t", summary="s")]


register(APITestAgent)


@pytest.fixture(scope="session")
async def db_schema() -> AsyncIterator[None]:
    """Creates every app-DB table once per test session against whatever
    DATABASE_URL points at (idempotent — `checkfirst` is on by default, so this
    is a no-op if the schema already exists). Only tests that actually need a
    database depend on this (directly or via `client`/`db_clean`) — the rest
    (health checks, pure unit tests) never touch it and work with no database
    available at all.

    Deliberately does not drop the schema afterwards: DATABASE_URL may point at
    a shared dev database (e.g. the same `appdb` the Compose stack uses), and a
    developer running `pytest` locally shouldn't wipe out tables they were
    looking at in the UI a moment ago. CI starts from a fresh service container
    every run, so there's nothing to clean up there either.
    """
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield
    await engine.dispose()


@pytest.fixture
async def db_clean(db_schema: None) -> AsyncIterator[None]:
    """Wipes every table after each test so tests that request DB access never
    see another test's rows, without needing a transaction-rollback dance that
    would fight with the API's own per-request sessions."""
    yield
    async with async_session_maker() as session:
        for table in reversed(Base.metadata.sorted_tables):
            await session.execute(table.delete())
        await session.commit()


@pytest.fixture
async def client(db_clean: None) -> AsyncIterator[AsyncClient]:
    await sync_agents_from_registry()  # db_clean wipes `agents` after every test; resync before each
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
