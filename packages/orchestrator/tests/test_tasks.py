from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from appdb import async_session_maker, get_settings
from appdb.models import Agent, AgentRun, AIProvider, DataSource, Finding
from appdb.security import encrypt_secret
from sqlalchemy import select
from sqlalchemy.engine import make_url
from sw_agents.base import Finding as AgentFinding
from sw_agents.base import Severity
from sw_agents.registry import get_agent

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


def _finding(entity: str, title: str, summary: str = "s", severity: Severity = Severity.WARNING) -> AgentFinding:
    return AgentFinding(severity=severity, entity_type="application", entity_name=entity, title=title, summary=summary)


async def _findings_by_title(agent_id: str) -> dict[str, list[Finding]]:
    async with async_session_maker() as session:
        rows = (
            await session.execute(select(Finding).where(Finding.agent_id == agent_id).order_by(Finding.created_at))
        ).scalars().all()
    by_title: dict[str, list[Finding]] = {}
    for row in rows:
        by_title.setdefault(row.title, []).append(row)
    return by_title


@pytest.fixture
def scripted() -> Iterator[Any]:
    """conftest's ScriptedAgent, looked up through the registry rather than
    imported (importing conftest would re-run its registrations)."""
    agent = get_agent("test-scripted-agent")
    agent.SCRIPT, agent.FAIL = [], False  # type: ignore[attr-defined]
    yield agent
    agent.SCRIPT, agent.FAIL = [], False  # type: ignore[attr-defined]


async def test_recurring_findings_update_in_place_and_absent_ones_resolve(db_clean: None, scripted: Any):
    agent_id = await _configure_agent(scripted.key)

    scripted.SCRIPT = [_finding("app-a", "a: stuck"), _finding("app-b", "b: slow")]
    first_run = await _queue_run(agent_id)
    await tasks._run_agent_async(first_run)

    by_title = await _findings_by_title(agent_id)
    async with async_session_maker() as session:
        snoozed = await session.get(Finding, by_title["b: slow"][0].id)
        assert snoozed is not None
        snoozed.status = "snoozed"
        await session.commit()

    scripted.SCRIPT = [
        _finding("app-a", "a: stuck", summary="worse now", severity=Severity.CRITICAL),
        _finding("app-c", "c: new"),
    ]
    await tasks._run_agent_async(await _queue_run(agent_id))

    by_title = await _findings_by_title(agent_id)
    [a] = by_title["a: stuck"]
    assert a.agent_run_id == first_run  # still the run that first raised it
    assert a.occurrence_count == 2
    assert a.summary == "worse now"
    assert a.severity == "critical"
    assert a.status == "new"
    assert a.last_seen_at > a.created_at

    [b] = by_title["b: slow"]
    assert b.status == "resolved"  # a snoozed finding still resolves once the condition clears

    [c] = by_title["c: new"]
    assert (c.status, c.occurrence_count) == ("new", 1)

    # Recurring after being resolved opens a fresh finding rather than reviving the old one.
    scripted.SCRIPT = [_finding("app-b", "b: slow")]
    await tasks._run_agent_async(await _queue_run(agent_id))
    by_title = await _findings_by_title(agent_id)
    assert [f.status for f in by_title["b: slow"]] == ["resolved", "new"]
    assert by_title["a: stuck"][0].status == "resolved"
    assert by_title["c: new"][0].status == "resolved"


async def test_duplicates_from_before_deduplication_collapse_to_the_newest(db_clean: None, scripted: Any):
    agent_id = await _configure_agent(scripted.key)
    legacy_run = await _queue_run(agent_id)
    async with async_session_maker() as session:
        for minutes_ago in (30, 15, 0):
            session.add(
                Finding(
                    agent_id=agent_id, agent_run_id=legacy_run, severity="warning", entity_type="application",
                    entity_name="app-a", title="a: stuck", summary="old", evidence={},
                    last_seen_at=datetime.now(UTC) - timedelta(minutes=minutes_ago),
                )
            )
        await session.commit()

    scripted.SCRIPT = [_finding("app-a", "a: stuck")]
    await tasks._run_agent_async(await _queue_run(agent_id))

    rows = (await _findings_by_title(agent_id))["a: stuck"]
    open_rows = [r for r in rows if r.status == "new"]
    assert len(rows) == 3 and len(open_rows) == 1
    assert open_rows[0].occurrence_count == 2  # the newest legacy row carried forward


async def test_a_failed_run_resolves_nothing(db_clean: None, scripted: Any):
    agent_id = await _configure_agent(scripted.key)
    scripted.SCRIPT = [_finding("app-a", "a: stuck")]
    await tasks._run_agent_async(await _queue_run(agent_id))

    scripted.FAIL = True
    failed_run = await _queue_run(agent_id)
    await tasks._run_agent_async(failed_run)

    async with async_session_maker() as session:
        run = await session.get(AgentRun, failed_run)
        assert run is not None and run.status == "error"
    [a] = (await _findings_by_title(agent_id))["a: stuck"]
    assert (a.status, a.occurrence_count) == ("new", 1)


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
