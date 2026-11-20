"""Celery task bodies. Kept separate from ``celery_app`` (which only wires up
the app/broker/schedule) so the heavier imports here don't load unless a task
actually runs.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

from appdb import async_session_maker
from appdb.models import AgentRun
from appdb.models.agent import Agent
from appdb.models.ai_provider import AIProvider
from appdb.models.data_source import DataSource
from appdb.models.finding import Finding as FindingRow
from appdb.security import decrypt_secret
from connectors.builtin import register_builtin_adapters
from connectors.registry import create_adapter
from connectors.types import DataSourceKind
from modelrouter.router import ModelRouter
from modelrouter.types import ProviderConfig, ProviderKind
from sqlalchemy import select
from sw_agents.base import AgentContext
from sw_agents.builtin import register_builtin_agents
from sw_agents.registry import get_agent

from orchestrator.celery_app import celery_app

register_builtin_adapters()
register_builtin_agents()


@celery_app.task(name="orchestrator.run_agent")
def run_agent(agent_run_id: str) -> None:
    asyncio.run(_run_agent_async(agent_run_id))


async def _run_agent_async(agent_run_id: str) -> None:
    async with async_session_maker() as session:
        run = await session.get(AgentRun, agent_run_id)
        if run is None:
            return  # the run row disappeared (deleted?) between dispatch and execution

        async def fail(message: str) -> None:
            run.status = "error"
            run.error = message
            run.finished_at = datetime.now(UTC)
            await session.commit()

        agent_config = await session.get(Agent, run.agent_id)
        if agent_config is None:
            return await fail("agent config was deleted before this run started")

        try:
            agent_cls = get_agent(agent_config.key)
        except KeyError:
            return await fail(f"agent {agent_config.key!r} is no longer registered in code")

        data_source = None
        if agent_config.data_source_id is not None:
            data_source = await session.get(DataSource, agent_config.data_source_id)
        else:
            data_source = (
                await session.execute(select(DataSource).where(DataSource.is_default.is_(True)))
            ).scalars().first()
        if data_source is None:
            return await fail("no data source configured for this agent, and no default data source exists")

        provider_row = None
        if agent_config.ai_provider_id is not None:
            provider_row = await session.get(AIProvider, agent_config.ai_provider_id)
        else:
            provider_row = (
                await session.execute(select(AIProvider).where(AIProvider.is_default.is_(True)))
            ).scalars().first()
        if provider_row is None:
            return await fail("no AI provider configured for this agent, and no default provider exists")

        adapter_config = {
            **data_source.config,
            "credentials": decrypt_secret(data_source.credentials_encrypted),
        }
        adapter = create_adapter(DataSourceKind(data_source.kind), adapter_config)

        provider_config = ProviderConfig(
            id=provider_row.id,
            kind=ProviderKind(provider_row.kind),
            name=provider_row.name,
            default_model=provider_row.default_model,
            base_url=provider_row.base_url,
            api_key=decrypt_secret(provider_row.api_key_encrypted) if provider_row.api_key_encrypted else None,
        )
        model_router = ModelRouter(provider_config, budget_usd=agent_config.budget_usd)
        ctx = AgentContext(data_source=adapter, model_router=model_router, params=agent_config.params)

        try:
            findings = await agent_cls().run(ctx)
        except Exception as exc:  # noqa: BLE001 - recorded on the run, not swallowed
            return await fail(f"{type(exc).__name__}: {exc}")

        for finding in findings:
            session.add(
                FindingRow(
                    agent_run_id=run.id,
                    severity=finding.severity.value,
                    entity_type=finding.entity_type,
                    entity_name=finding.entity_name,
                    title=finding.title,
                    summary=finding.summary,
                    recommended_action=finding.recommended_action,
                    evidence=finding.evidence,
                )
            )

        run.status = "success"
        run.finished_at = datetime.now(UTC)
        await session.commit()
