from __future__ import annotations

from collections.abc import AsyncIterator
from typing import ClassVar

import pytest
from appdb import Base, async_session_maker, engine
from connectors.builtin import register_builtin_adapters
from sw_agents.base import AgentContext, BaseAgent, Finding, Severity
from sw_agents.registry import register

register_builtin_adapters()

#: A minimal real agent, registered once for the whole test session, used to
#: exercise the full dispatch -> run -> persist pipeline without depending on
#: any of the Phase 3/4 business agents (which don't exist yet). Its `run()`
#: calls `test_connection()` on the real adapter it's given — a genuine
#: network round trip — rather than mocking the data source away.
class ProbeAgent(BaseAgent):
    key = "test-probe-agent"
    name = "Test Probe Agent"
    category = "test"
    default_schedule_cron = "*/5 * * * *"

    async def run(self, ctx: AgentContext) -> list[Finding]:
        await ctx.data_source.test_connection()
        return [
            Finding(
                severity=Severity.INFO,
                entity_type="probe",
                entity_name="test",
                title="probe ok",
                summary=f"model={ctx.model_router.provider.default_model}",
            )
        ]


class FailingAgent(BaseAgent):
    key = "test-failing-agent"
    name = "Test Failing Agent"
    category = "test"
    default_schedule_cron = "*/5 * * * *"

    async def run(self, ctx: AgentContext) -> list[Finding]:
        raise RuntimeError("deliberate failure for test coverage")


class ScriptedAgent(BaseAgent):
    """Returns whatever a test put in ``SCRIPT`` — for exercising how findings
    are persisted across runs without depending on warehouse contents."""

    key = "test-scripted-agent"
    name = "Test Scripted Agent"
    category = "test"
    default_schedule_cron = "*/5 * * * *"

    SCRIPT: ClassVar[list[Finding]] = []
    FAIL: ClassVar[bool] = False
    LAST_CTX: ClassVar[AgentContext | None] = None

    async def run(self, ctx: AgentContext) -> list[Finding]:
        ScriptedAgent.LAST_CTX = ctx
        if ScriptedAgent.FAIL:
            raise RuntimeError("scripted failure")
        return list(ScriptedAgent.SCRIPT)


register(ProbeAgent)
register(FailingAgent)
register(ScriptedAgent)


@pytest.fixture(scope="session")
async def db_schema() -> AsyncIterator[None]:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield
    await engine.dispose()


@pytest.fixture
async def db_clean(db_schema: None) -> AsyncIterator[None]:
    yield
    async with async_session_maker() as session:
        for table in reversed(Base.metadata.sorted_tables):
            await session.execute(table.delete())
        await session.commit()
