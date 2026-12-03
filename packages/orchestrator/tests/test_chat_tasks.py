from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from appdb import async_session_maker, get_settings
from appdb.models import (
    Agent,
    AgentRun,
    AIProvider,
    ChatConversation,
    ChatMessage,
    DataSource,
    Finding,
)
from appdb.security import encrypt_secret
from sqlalchemy import select
from sqlalchemy.engine import make_url
from sw_agents.agentic import QueryRecord
from sw_agents.chat import ChatAnswer

from orchestrator import chat_tasks
from orchestrator.registry_sync import sync_agents_from_registry

pytestmark = pytest.mark.asyncio


async def _defaults() -> str:
    """A default data source and AI provider (chat uses the defaults), and the
    probe agent's id."""
    url = make_url(get_settings().database_url)
    async with async_session_maker() as session:
        session.add_all(
            [
                DataSource(
                    name="default-ds", kind="postgres", is_default=True,
                    config={"host": url.host, "port": url.port or 5432, "database": url.database,
                            "user": url.username, "schema": "public"},
                    credentials_encrypted=encrypt_secret(url.password or ""),
                ),
                AIProvider(name="default-ai", kind="anthropic", default_model="claude-test-model", is_default=True),
            ]
        )
        await sync_agents_from_registry(session)
        agent = (await session.execute(select(Agent).where(Agent.key == "test-probe-agent"))).scalar_one()
        await session.commit()
        return agent.id


async def _seed(agent_id: str) -> tuple[str, str]:
    """An open finding, a long-resolved one, a failed run, and a conversation
    with one answered message; returns (open finding id, conversation id)."""
    now = datetime.now(UTC)
    async with async_session_maker() as session:
        run = AgentRun(agent_id=agent_id, status="error", error="warehouse timed out",
                       started_at=now - timedelta(minutes=10), finished_at=now - timedelta(minutes=9))
        session.add(run)
        await session.flush()
        open_finding = Finding(
            agent_id=agent_id, agent_run_id=run.id, severity="critical", entity_type="application",
            entity_name="admin.Orders", title="admin.Orders: application not running", summary="crashed",
            recommended_action="Restart it.", evidence={"sample_message": "CRASH"}, status="new",
        )
        old = Finding(
            agent_id=agent_id, agent_run_id=run.id, severity="info", entity_type="node", entity_name="n1",
            title="old and resolved", summary="s", evidence={}, status="resolved",
            updated_at=now - timedelta(days=30),
        )
        conversation = ChatConversation(title="What is broken?")
        session.add_all([open_finding, old, conversation])
        await session.flush()
        session.add(
            ChatMessage(conversation_id=conversation.id, question="What is broken?", scopes=["findings"],
                        answer="admin.Orders crashed.", status="answered", evidence={},
                        created_at=now - timedelta(minutes=5))
        )
        await session.commit()
        return open_finding.id, conversation.id


async def _ask(conversation_id: str, question: str, scopes: list[str], finding_id: str | None = None) -> str:
    async with async_session_maker() as session:
        message = ChatMessage(conversation_id=conversation_id, question=question, scopes=scopes,
                              finding_id=finding_id, status="pending", evidence={})
        session.add(message)
        await session.commit()
        return message.id


async def test_a_chat_message_is_answered_with_the_selected_context(
    db_clean: None, monkeypatch: pytest.MonkeyPatch
):
    agent_id = await _defaults()
    finding_id, conversation_id = await _seed(agent_id)
    message_id = await _ask(conversation_id, "How do I fix it?", ["findings", "agents"], finding_id)
    seen: dict[str, Any] = {}

    async def fake_answer(router: Any, adapter: Any, **kwargs: Any) -> ChatAnswer:
        seen.update(kwargs)
        return ChatAnswer("**Restart** admin.Orders.", [QueryRecord(id="q1", sql="SELECT 1", purpose="p")],
                          ["Findings: 1 open"])

    monkeypatch.setattr(chat_tasks, "answer_chat", fake_answer)
    await chat_tasks._answer_chat_message_async(message_id)

    async with async_session_maker() as session:
        message = await session.get(ChatMessage, message_id)
        conversation = await session.get(ChatConversation, conversation_id)
    assert message is not None and conversation is not None
    assert (message.status, message.answer) == ("answered", "**Restart** admin.Orders.")
    assert message.evidence == {"queries": [QueryRecord(id="q1", sql="SELECT 1", purpose="p").as_evidence()],
                                "context": ["Findings: 1 open"]}
    assert conversation.updated_at == message.answered_at

    assert seen["question"] == "How do I fix it?" and seen["scopes"] == ["findings", "agents"]
    assert seen["history"] == [("What is broken?", "admin.Orders crashed.")]
    assert [f["title"] for f in seen["findings"]] == ["admin.Orders: application not running"]  # not the old one
    assert seen["focus_finding"]["evidence"] == {"sample_message": "CRASH"}
    probe = next(a for a in seen["agents"] if a["key"] == "test-probe-agent")
    assert probe["open_findings"] == 1 and probe["recent_runs"][0]["error"] == "warehouse timed out"
    assert probe["recent_runs"][0]["duration_seconds"] == 60
    assert probe["next_run_at"] is not None


async def test_unselected_topics_are_not_gathered(db_clean: None, monkeypatch: pytest.MonkeyPatch):
    agent_id = await _defaults()
    _, conversation_id = await _seed(agent_id)
    message_id = await _ask(conversation_id, "How are the nodes?", ["resources"])
    seen: dict[str, Any] = {}

    async def fake_answer(router: Any, adapter: Any, **kwargs: Any) -> ChatAnswer:
        seen.update(kwargs)
        return ChatAnswer("Fine.", [])

    monkeypatch.setattr(chat_tasks, "answer_chat", fake_answer)
    await chat_tasks._answer_chat_message_async(message_id)
    assert seen["findings"] is None and seen["agents"] is None and seen["focus_finding"] is None


async def test_chat_without_a_default_provider_fails_clearly(db_clean: None):
    async with async_session_maker() as session:
        conversation = ChatConversation(title="t")
        session.add(conversation)
        await session.commit()
    message_id = await _ask(conversation.id, "?", ["findings"])
    await chat_tasks._answer_chat_message_async(message_id)
    async with async_session_maker() as session:
        message = await session.get(ChatMessage, message_id)
    assert message is not None and message.status == "error"
    assert message.error == "no data source configured for chat, and no default data source exists"


async def test_a_failed_chat_answer_is_recorded(db_clean: None, monkeypatch: pytest.MonkeyPatch):
    agent_id = await _defaults()
    _, conversation_id = await _seed(agent_id)
    message_id = await _ask(conversation_id, "?", ["findings"])

    async def broken(*_args: Any, **_kwargs: Any) -> ChatAnswer:
        raise RuntimeError("model unavailable")

    monkeypatch.setattr(chat_tasks, "answer_chat", broken)
    await chat_tasks._answer_chat_message_async(message_id)
    async with async_session_maker() as session:
        message = await session.get(ChatMessage, message_id)
    assert message is not None and message.status == "error" and "model unavailable" in (message.error or "")
