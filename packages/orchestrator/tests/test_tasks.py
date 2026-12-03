from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from appdb import async_session_maker, get_settings
from appdb.models import Agent, AgentRun, AIProvider, DataSource, Finding, FindingQuestion
from appdb.security import encrypt_secret
from sqlalchemy import select
from sqlalchemy.engine import make_url
from sw_agents.agentic import QueryRecord
from sw_agents.base import Finding as AgentFinding
from sw_agents.base import FindingKind, Severity
from sw_agents.followup import FollowUpAnswer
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


def _finding(
    entity: str, title: str, summary: str = "s", severity: Severity = Severity.WARNING,
    kind: FindingKind = FindingKind.ALERT,
) -> AgentFinding:
    return AgentFinding(
        severity=severity, entity_type="application", entity_name=entity, title=title, summary=summary, kind=kind
    )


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
    agent.SCRIPT, agent.FAIL, agent.LAST_CTX = [], False, None  # type: ignore[attr-defined]
    yield agent
    agent.SCRIPT, agent.FAIL, agent.LAST_CTX = [], False, None  # type: ignore[attr-defined]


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


async def test_insights_stay_open_when_a_later_run_does_not_repeat_them(db_clean: None, scripted: Any):
    agent_id = await _configure_agent(scripted.key)
    scripted.SCRIPT = [
        _finding("app-a", "a: stuck"),
        _finding("node-1", "CPU precedes backpressure", kind=FindingKind.INSIGHT),
    ]
    await tasks._run_agent_async(await _queue_run(agent_id))
    scripted.SCRIPT = []
    await tasks._run_agent_async(await _queue_run(agent_id))

    by_title = await _findings_by_title(agent_id)
    assert by_title["a: stuck"][0].status == "resolved"
    [insight] = by_title["CPU precedes backpressure"]
    assert (insight.kind, insight.status) == ("insight", "new")


async def test_agents_see_open_findings_and_why_they_ran_and_usage_is_recorded(db_clean: None, scripted: Any):
    agent_id = await _configure_agent(scripted.key)
    scripted.SCRIPT = [_finding("app-a", "a: stuck")]
    await tasks._run_agent_async(await _queue_run(agent_id))

    run_id = await _queue_run(agent_id)
    await tasks._run_agent_async(run_id, "findings")
    ctx = scripted.LAST_CTX
    assert ctx.trigger == "findings"
    [seen] = ctx.open_findings
    assert (seen.agent_key, seen.title, seen.kind, seen.occurrence_count) == (scripted.key, "a: stuck", "alert", 1)

    async with async_session_maker() as session:
        run = await session.get(AgentRun, run_id)
        assert run is not None and (run.tokens_used, run.cost_estimate_usd) == (0, 0.0)


async def _seed_question(agent_id: str, text: str, status: str = "pending", answer: str | None = None) -> tuple[str, str]:
    async with async_session_maker() as session:
        finding = (await session.execute(select(Finding).where(Finding.agent_id == agent_id))).scalars().first()
        if finding is None:
            run = AgentRun(agent_id=agent_id, status="success")
            session.add(run)
            await session.flush()
            finding = Finding(
                agent_id=agent_id, agent_run_id=run.id, severity="warning", entity_type="application",
                entity_name="app-a", title="a: stuck", summary="stuck", evidence={},
            )
            session.add(finding)
            await session.flush()
        question = FindingQuestion(finding_id=finding.id, question=text, status=status, answer=answer, evidence={})
        session.add(question)
        await session.commit()
        return finding.id, question.id


async def test_follow_up_questions_are_answered_with_earlier_ones_as_context(
    db_clean: None, monkeypatch: pytest.MonkeyPatch
):
    agent_id = await _configure_agent("test-probe-agent")
    await _seed_question(agent_id, "Is this new?", status="answered", answer="No.")
    _, question_id = await _seed_question(agent_id, "Why?")

    seen: dict[str, Any] = {}

    async def fake_answer(router: Any, adapter: Any, **kwargs: Any) -> FollowUpAnswer:
        seen.update(kwargs)
        # BigQuery hands back plain DATEs (not datetimes) for DATE(...) columns.
        record = QueryRecord(id="q1", sql="SELECT 1", purpose="p", sample_rows=[{"day": date(2026, 12, 1), "n": 3}])
        return FollowUpAnswer(answer="Because the node is saturated.", queries=[record])

    monkeypatch.setattr(tasks, "answer_follow_up", fake_answer)
    await tasks._answer_question_async(question_id)

    async with async_session_maker() as session:
        question = await session.get(FindingQuestion, question_id)
    assert question is not None
    assert (question.status, question.answer) == ("answered", "Because the node is saturated.")
    assert question.evidence["queries"][0]["sql"] == "SELECT 1"
    assert question.evidence["queries"][0]["sample_rows"] == [{"day": "2026-12-01", "n": 3}]
    assert question.answered_at is not None
    assert seen["history"] == [("Is this new?", "No.")]
    assert seen["question"] == "Why?" and seen["finding"]["title"] == "a: stuck"


async def test_a_failed_answer_is_recorded_on_the_question(db_clean: None, monkeypatch: pytest.MonkeyPatch):
    agent_id = await _configure_agent("test-probe-agent")
    _, question_id = await _seed_question(agent_id, "Why?")

    async def broken(*_args: Any, **_kwargs: Any) -> FollowUpAnswer:
        raise RuntimeError("model unavailable")

    monkeypatch.setattr(tasks, "answer_follow_up", broken)
    await tasks._answer_question_async(question_id)
    async with async_session_maker() as session:
        question = await session.get(FindingQuestion, question_id)
    assert question is not None and question.status == "error" and "model unavailable" in (question.error or "")

async def test_an_answer_that_cannot_be_saved_does_not_stay_pending(
    db_clean: None, monkeypatch: pytest.MonkeyPatch
):
    agent_id = await _configure_agent("test-probe-agent")
    _, question_id = await _seed_question(agent_id, "Why?")

    class Unsaveable:
        def as_evidence(self) -> dict[str, Any]:
            return {"value": object()}  # not JSON-serialisable

    async def fake_answer(*_args: Any, **_kwargs: Any) -> FollowUpAnswer:
        return FollowUpAnswer(answer="ok", queries=[Unsaveable()])  # type: ignore[list-item]

    monkeypatch.setattr(tasks, "answer_follow_up", fake_answer)
    await tasks._answer_question_async(question_id)
    async with async_session_maker() as session:
        question = await session.get(FindingQuestion, question_id)
    assert question is not None and question.status == "error" and "couldn't be saved" in (question.error or "")
    assert question.answer is None


def test_model_errors_are_described_without_provider_payloads():
    import litellm
    from modelrouter.router import BudgetExceededError

    from orchestrator.tasks import _describe_model_error

    noisy = litellm.RateLimitError(
        message='geminiException - {"error": {"code": 429, "details": [...]}}', llm_provider="gemini", model="m"
    )
    assert "rate limit" in _describe_model_error(noisy) and "{" not in _describe_model_error(noisy)
    assert _describe_model_error(BudgetExceededError("spent $0.21 of $0.20")).endswith("spent $0.21 of $0.20")
    assert _describe_model_error(ValueError("bad\n  long trace")) == "ValueError: bad"
    overloaded = litellm.ServiceUnavailableError(message="GeminiException - {...}", llm_provider="gemini", model="m")
    assert "unavailable" in _describe_model_error(overloaded) and "{" not in _describe_model_error(overloaded)
