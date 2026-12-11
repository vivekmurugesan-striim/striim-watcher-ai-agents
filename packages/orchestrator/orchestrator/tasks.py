"""Celery task bodies. Kept separate from ``celery_app`` (which only wires up
the app/broker/schedule) so the heavier imports here don't load unless a task
actually runs.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime

from appdb import async_session_maker
from appdb.models import AgentRun, FindingQuestion
from appdb.models.agent import Agent
from appdb.models.ai_provider import AIProvider
from appdb.models.data_source import DataSource
from appdb.models.finding import OPEN_FINDING_STATUSES
from appdb.models.finding import Finding as FindingRow
from appdb.security import decrypt_secret
from connectors.base import DataSourceAdapter
from connectors.builtin import register_builtin_adapters
from connectors.diagnostics import describe_connection_error
from connectors.registry import create_adapter
from connectors.types import DataSourceKind
from modelrouter.router import BudgetExceededError, ModelRouter
from modelrouter.types import ProviderConfig, ProviderKind
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sw_agents.base import AgentContext, Finding, FindingKind, OpenFinding
from sw_agents.builtin import register_builtin_agents
from sw_agents.followup import answer_follow_up
from sw_agents.registry import get_agent

from orchestrator.celery_app import RUN_TIME_LIMIT_SECONDS, celery_app, run_async

register_builtin_adapters()
register_builtin_agents()


@celery_app.task(name="orchestrator.run_agent", time_limit=RUN_TIME_LIMIT_SECONDS)
def run_agent(agent_run_id: str, trigger: str = "schedule") -> None:
    run_async(_run_agent_async(agent_run_id, trigger))


@celery_app.task(name="orchestrator.answer_question", time_limit=RUN_TIME_LIMIT_SECONDS)
def answer_question(question_id: str) -> None:
    run_async(_answer_question_async(question_id))


logger = logging.getLogger(__name__)


def _describe_model_error(exc: Exception) -> str:
    """A message an operator can act on. Provider errors embed whole JSON
    payloads; the details stay in the worker log, not the UI."""
    name = type(exc).__name__
    if name == "RateLimitError":
        return (
            "The AI provider's rate limit was hit, even after waiting and retrying. Try again in "
            "a minute, or point this agent at a model or plan with a higher quota."
        )
    if name in {"ServiceUnavailableError", "InternalServerError", "Timeout", "APIConnectionError"}:
        return (
            "The AI provider was unavailable (overloaded, erroring or unreachable), even after "
            "retrying. Try again in a few minutes."
        )
    if name in {"AuthenticationError", "PermissionDeniedError"}:
        return "The AI provider rejected the API key. Check it under Settings → AI providers."
    if isinstance(exc, BudgetExceededError):
        return f"Stopped at the per-run cost budget: {exc}"
    first_line = str(exc).strip().splitlines()[0] if str(exc).strip() else ""
    first_line = first_line.split(" - {", 1)[0]  # litellm appends the provider's raw JSON
    return f"{name}: {first_line}"[:500]

@dataclass
class _Runtime:
    adapter: DataSourceAdapter
    model_router: ModelRouter


async def _resolve_runtime(session: AsyncSession, agent_config: Agent) -> _Runtime | str:
    """The agent's own data source and AI provider, falling back to the
    defaults — or an error message saying which one is missing."""
    return await _runtime_for(
        session,
        data_source_id=agent_config.data_source_id,
        ai_provider_id=agent_config.ai_provider_id,
        budget_usd=agent_config.budget_usd,
        owner="this agent",
    )


async def _runtime_for(
    session: AsyncSession,
    *,
    data_source_id: str | None,
    ai_provider_id: str | None,
    budget_usd: float | None,
    owner: str,
) -> _Runtime | str:
    data_source = None
    if data_source_id is not None:
        data_source = await session.get(DataSource, data_source_id)
    else:
        data_source = (
            await session.execute(select(DataSource).where(DataSource.is_default.is_(True)))
        ).scalars().first()
    if data_source is None:
        return f"no data source configured for {owner}, and no default data source exists"

    provider_row = None
    if ai_provider_id is not None:
        provider_row = await session.get(AIProvider, ai_provider_id)
    else:
        provider_row = (
            await session.execute(select(AIProvider).where(AIProvider.is_default.is_(True)))
        ).scalars().first()
    if provider_row is None:
        return f"no AI provider configured for {owner}, and no default provider exists"

    adapter = create_adapter(
        DataSourceKind(data_source.kind),
        {**data_source.config, "credentials": decrypt_secret(data_source.credentials_encrypted)},
    )
    provider_config = ProviderConfig(
        id=provider_row.id,
        kind=ProviderKind(provider_row.kind),
        name=provider_row.name,
        default_model=provider_row.default_model,
        base_url=provider_row.base_url,
        api_key=decrypt_secret(provider_row.api_key_encrypted) if provider_row.api_key_encrypted else None,
    )
    return _Runtime(adapter, ModelRouter(provider_config, budget_usd=budget_usd))


async def _open_findings(session: AsyncSession) -> list[OpenFinding]:
    rows = await session.execute(
        select(FindingRow, Agent.key)
        .join(Agent, Agent.id == FindingRow.agent_id)
        .where(FindingRow.status.in_(OPEN_FINDING_STATUSES))
        .order_by(FindingRow.last_seen_at.desc())
        .limit(200)
    )
    return [
        OpenFinding(
            agent_key=key,
            severity=row.severity,
            kind=row.kind,
            entity_type=row.entity_type,
            entity_name=row.entity_name,
            title=row.title,
            summary=row.summary,
            recommended_action=row.recommended_action,
            first_seen_at=row.created_at,
            last_seen_at=row.last_seen_at,
            occurrence_count=row.occurrence_count,
            evidence=row.evidence or {},
        )
        for row, key in rows
    ]


async def _run_agent_async(agent_run_id: str, trigger: str = "schedule") -> None:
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

        runtime = await _resolve_runtime(session, agent_config)
        if isinstance(runtime, str):
            return await fail(runtime)

        ctx = AgentContext(
            data_source=runtime.adapter,
            model_router=runtime.model_router,
            params=agent_config.params,
            open_findings=await _open_findings(session),
            trigger=trigger,
        )

        try:
            findings = await agent_cls().run(ctx)
        except Exception as exc:  # noqa: BLE001 - recorded on the run, not swallowed
            _record_usage(run, runtime.model_router)
            known = describe_connection_error(runtime.adapter.dialect, runtime.adapter.config, exc)
            return await fail(known or f"{type(exc).__name__}: {exc}")

        await _persist_findings(session, agent_config.id, run.id, findings)

        _record_usage(run, runtime.model_router)
        run.status = "success"
        run.finished_at = datetime.now(UTC)
        await session.commit()


def _record_usage(run: AgentRun, model_router: ModelRouter) -> None:
    run.tokens_used = model_router.tokens_used
    run.cost_estimate_usd = round(model_router.spent_usd, 6)


async def _persist_findings(
    session: AsyncSession, agent_id: str, run_id: str, findings: list[Finding]
) -> None:
    """Updates this agent's matching open finding instead of inserting a
    duplicate each run, and resolves open *alerts* this run didn't produce.
    Resolving on absence is only sound because a successful run evaluated
    every applicable check (see ``sw_agents.deterministic.run_checks``);
    insights aren't re-derived every run, so they're left for a person."""
    now = datetime.now(UTC)
    open_rows = (
        await session.execute(
            select(FindingRow)
            .where(FindingRow.agent_id == agent_id, FindingRow.status.in_(OPEN_FINDING_STATUSES))
            .order_by(FindingRow.last_seen_at.desc(), FindingRow.created_at.desc())
        )
    ).scalars()
    open_by_key: dict[tuple[str, str, str], FindingRow] = {}
    for row in open_rows:
        key = (row.entity_type, row.entity_name, row.title)
        if key in open_by_key:
            # Duplicates written before findings were de-duplicated: keep the newest.
            row.status = "resolved"
        else:
            open_by_key[key] = row

    seen: set[tuple[str, str, str]] = set()
    for finding in findings:
        key = (finding.entity_type, finding.entity_name, finding.title)
        existing = open_by_key.get(key)
        if existing is None:
            row = FindingRow(
                agent_id=agent_id,
                agent_run_id=run_id,
                severity=finding.severity.value,
                kind=finding.kind.value,
                entity_type=finding.entity_type,
                entity_name=finding.entity_name,
                title=finding.title,
                summary=finding.summary,
                recommended_action=finding.recommended_action,
                evidence=finding.evidence,
                last_seen_at=now,
            )
            session.add(row)
            open_by_key[key] = row
        else:
            existing.severity = finding.severity.value
            existing.kind = finding.kind.value
            existing.summary = finding.summary
            existing.recommended_action = finding.recommended_action
            existing.evidence = finding.evidence
            existing.last_seen_at = now
            if key not in seen:
                existing.occurrence_count += 1
        seen.add(key)

    for key, row in open_by_key.items():
        if key not in seen and row.kind == FindingKind.ALERT.value:
            row.status = "resolved"


async def _answer_question_async(question_id: str) -> None:
    async with async_session_maker() as session:
        question = await session.get(FindingQuestion, question_id)
        if question is None or question.status != "pending":
            return

        async def fail(message: str) -> None:
            question.status = "error"
            question.error = message
            question.answered_at = datetime.now(UTC)
            await session.commit()

        finding = await session.get(FindingRow, question.finding_id)
        if finding is None:
            return await fail("the finding was deleted")
        agent_config = await session.get(Agent, finding.agent_id)
        if agent_config is None:
            return await fail("the agent that raised this finding no longer exists")
        runtime = await _resolve_runtime(session, agent_config)
        if isinstance(runtime, str):
            return await fail(runtime)

        earlier = (
            await session.execute(
                select(FindingQuestion)
                .where(
                    FindingQuestion.finding_id == finding.id,
                    FindingQuestion.status == "answered",
                    FindingQuestion.created_at < question.created_at,
                )
                .order_by(FindingQuestion.created_at)
            )
        ).scalars().all()

        try:
            result = await answer_follow_up(
                runtime.model_router,
                runtime.adapter,
                finding={
                    "agent": agent_config.name,
                    "kind": finding.kind,
                    "severity": finding.severity,
                    "entity": f"{finding.entity_type} {finding.entity_name}",
                    "title": finding.title,
                    "summary": finding.summary,
                    "recommended_action": finding.recommended_action,
                    "first_seen_utc": finding.created_at,
                    "last_seen_utc": finding.last_seen_at,
                    "times_seen": finding.occurrence_count,
                    "status": finding.status,
                    "evidence": finding.evidence,
                },
                history=[(q.question, q.answer or "") for q in earlier],
                question=question.question,
            )
        except Exception as exc:
            logger.warning("follow-up question %s failed", question_id, exc_info=exc)
            question.cost_estimate_usd = round(runtime.model_router.spent_usd, 6)
            return await fail(_describe_model_error(exc))

        question.answer = result.answer
        question.evidence = {"queries": [q.as_evidence() for q in result.queries]}
        question.cost_estimate_usd = round(runtime.model_router.spent_usd, 6)
        question.status = "answered"
        question.answered_at = datetime.now(UTC)
        try:
            await session.commit()
        except Exception:
            # Never leave the question "pending" forever: record that saving failed.
            logger.exception("couldn't save the answer to follow-up question %s", question_id)
            await session.rollback()  # discards the unsaveable answer; the row reloads as pending
            question.cost_estimate_usd = round(runtime.model_router.spent_usd, 6)
            await fail("The answer couldn't be saved; see the worker log.")
