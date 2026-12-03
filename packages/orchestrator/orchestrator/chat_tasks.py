"""Answers questions asked on the Chat screen: gathers the findings and agent
details the question is about, then hands them to ``sw_agents.chat``."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from appdb import async_session_maker
from appdb.models import AgentRun, ChatConversation, ChatMessage
from appdb.models.agent import Agent
from appdb.models.finding import OPEN_FINDING_STATUSES
from appdb.models.finding import Finding as FindingRow
from croniter import croniter
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sw_agents.chat import answer_chat
from sw_agents.registry import list_agents

from orchestrator.celery_app import RUN_TIME_LIMIT_SECONDS, celery_app, run_async
from orchestrator.tasks import _describe_model_error, _runtime_for

logger = logging.getLogger(__name__)

#: Spend cap for answering one chat question.
CHAT_BUDGET_USD = 0.50
#: Resolved findings this recent are included alongside the open ones.
RESOLVED_LOOKBACK = timedelta(days=7)
RUNS_PER_AGENT = 5


@celery_app.task(name="orchestrator.answer_chat_message", time_limit=RUN_TIME_LIMIT_SECONDS)
def answer_chat_message(message_id: str) -> None:
    run_async(_answer_chat_message_async(message_id))


def _finding_dict(row: FindingRow, agent_name: str, *, with_evidence: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {
        "agent": agent_name,
        "status": row.status,
        "severity": row.severity,
        "kind": row.kind,
        "entity_type": row.entity_type,
        "entity_name": row.entity_name,
        "title": row.title,
        "summary": row.summary,
        "recommended_action": row.recommended_action,
        "first_seen_at": row.created_at,
        "last_seen_at": row.last_seen_at,
        "occurrence_count": row.occurrence_count,
    }
    if with_evidence:
        out["evidence"] = row.evidence
    return out


async def _findings(session: AsyncSession, now: datetime) -> list[dict[str, Any]]:
    rows = await session.execute(
        select(FindingRow, Agent.name)
        .join(Agent, Agent.id == FindingRow.agent_id)
        .where(
            or_(
                FindingRow.status.in_(OPEN_FINDING_STATUSES),
                FindingRow.updated_at >= now - RESOLVED_LOOKBACK,
            )
        )
        .order_by(FindingRow.last_seen_at.desc())
        .limit(200)
    )
    return [_finding_dict(row, name) for row, name in rows]


async def _agents(session: AsyncSession, now: datetime) -> list[dict[str, Any]]:
    docs = {cls.key: cls for cls in list_agents()}
    open_counts = dict(
        (
            await session.execute(
                select(FindingRow.agent_id, func.count())
                .where(FindingRow.status.in_(OPEN_FINDING_STATUSES))
                .group_by(FindingRow.agent_id)
            )
        ).all()
    )
    out = []
    for agent in (await session.execute(select(Agent).order_by(Agent.name))).scalars():
        cls = docs.get(agent.key)
        runs = (
            await session.execute(
                select(AgentRun)
                .where(AgentRun.agent_id == agent.id)
                .order_by(AgentRun.started_at.desc())
                .limit(RUNS_PER_AGENT)
            )
        ).scalars()
        next_run = None
        if agent.enabled and cls is not None and croniter.is_valid(agent.schedule_cron):
            next_run = f"{croniter(agent.schedule_cron, now).get_next(datetime):%Y-%m-%d %H:%M} UTC"
        out.append(
            {
                "name": agent.name,
                "key": agent.key,
                "category": agent.category,
                "enabled": agent.enabled,
                "registered": cls is not None,
                "description": cls.description if cls is not None else "",
                "schedule_cron": agent.schedule_cron,
                "next_run_at": next_run,
                "open_findings": open_counts.get(agent.id, 0),
                "recent_runs": [
                    {
                        "started_at": run.started_at,
                        "status": run.status,
                        "duration_seconds": (
                            (run.finished_at - run.started_at).total_seconds() if run.finished_at else None
                        ),
                        "cost_usd": run.cost_estimate_usd,
                        "error": run.error,
                    }
                    for run in runs
                ],
            }
        )
    return out


async def _answer_chat_message_async(message_id: str) -> None:
    async with async_session_maker() as session:
        message = await session.get(ChatMessage, message_id)
        if message is None or message.status != "pending":
            return

        async def fail(error: str) -> None:
            message.status = "error"
            message.error = error
            message.answered_at = datetime.now(UTC)
            await session.commit()

        runtime = await _runtime_for(
            session, data_source_id=None, ai_provider_id=None, budget_usd=CHAT_BUDGET_USD, owner="chat"
        )
        if isinstance(runtime, str):
            return await fail(runtime)

        now = datetime.now(UTC)
        scopes = [str(s) for s in message.scopes or []]
        focus = None
        if message.finding_id is not None:
            row = await session.get(FindingRow, message.finding_id)
            if row is not None:
                agent = await session.get(Agent, row.agent_id)
                focus = _finding_dict(row, agent.name if agent else "unknown agent", with_evidence=True)

        earlier = (
            await session.execute(
                select(ChatMessage)
                .where(
                    ChatMessage.conversation_id == message.conversation_id,
                    ChatMessage.status == "answered",
                    ChatMessage.created_at < message.created_at,
                )
                .order_by(ChatMessage.created_at)
            )
        ).scalars().all()

        try:
            result = await answer_chat(
                runtime.model_router,
                runtime.adapter,
                scopes=scopes,
                findings=await _findings(session, now) if "findings" in scopes else None,
                agents=await _agents(session, now) if "agents" in scopes else None,
                focus_finding=focus,
                history=[(m.question, m.answer or "") for m in earlier],
                question=message.question,
            )
        except Exception as exc:
            logger.warning("chat message %s failed", message_id, exc_info=exc)
            message.cost_estimate_usd = round(runtime.model_router.spent_usd, 6)
            return await fail(_describe_model_error(exc))

        message.answer = result.answer
        message.evidence = {
            "queries": [q.as_evidence() for q in result.queries],
            "context": result.context,
        }
        message.cost_estimate_usd = round(runtime.model_router.spent_usd, 6)
        message.status = "answered"
        message.answered_at = datetime.now(UTC)
        conversation = await session.get(ChatConversation, message.conversation_id)
        if conversation is not None:
            conversation.updated_at = message.answered_at
        try:
            await session.commit()
        except Exception:
            logger.exception("couldn't save the answer to chat message %s", message_id)
            await session.rollback()
            message.cost_estimate_usd = round(runtime.model_router.spent_usd, 6)
            await fail("The answer couldn't be saved; see the worker log.")
