from __future__ import annotations

import pytest
from appdb import async_session_maker
from appdb.models import ChatMessage
from httpx import AsyncClient

from app.api.v1.routes import chat as chat_route
from tests.test_findings import _seed_finding

pytestmark = pytest.mark.asyncio


@pytest.fixture
def queued(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    calls: list[str] = []
    monkeypatch.setattr(chat_route.answer_chat_message_task, "delay", lambda mid: calls.append(mid))
    return calls


async def _answer(message_id: str, text: str = "All good.") -> None:
    async with async_session_maker() as session:
        message = await session.get(ChatMessage, message_id)
        assert message is not None
        message.status, message.answer = "answered", text
        await session.commit()


async def test_first_question_starts_a_conversation(client: AsyncClient, queued: list[str]):
    resp = await client.post(
        "/api/v1/chat/messages",
        json={"question": "  Summarize all open findings  ", "scopes": ["findings", "agents", "findings"]},
    )
    assert resp.status_code == 202
    message = resp.json()
    assert message["status"] == "pending" and message["question"] == "Summarize all open findings"
    assert message["scopes"] == ["findings", "agents"]
    assert queued == [message["id"]]

    [conversation] = (await client.get("/api/v1/chat/conversations")).json()
    assert conversation["id"] == message["conversation_id"]
    assert conversation["title"] == "Summarize all open findings"

    messages = (await client.get(f"/api/v1/chat/conversations/{conversation['id']}/messages")).json()
    assert [m["id"] for m in messages] == [message["id"]]


async def test_follow_ups_wait_for_the_previous_answer(client: AsyncClient, queued: list[str]):
    first = (await client.post("/api/v1/chat/messages", json={"question": "a", "scopes": ["agents"]})).json()
    body = {"conversation_id": first["conversation_id"], "question": "b", "scopes": ["agents"]}
    resp = await client.post("/api/v1/chat/messages", json=body)
    assert resp.status_code == 409

    await _answer(first["id"])
    resp = await client.post("/api/v1/chat/messages", json=body)
    assert resp.status_code == 202 and resp.json()["conversation_id"] == first["conversation_id"]
    messages = (await client.get(f"/api/v1/chat/conversations/{first['conversation_id']}/messages")).json()
    assert [m["question"] for m in messages] == ["a", "b"]


async def test_a_question_about_one_finding_names_it(client: AsyncClient, queued: list[str]):
    finding_id = await _seed_finding(severity="critical")
    resp = await client.post(
        "/api/v1/chat/messages",
        json={"question": "How do I fix this?", "scopes": ["findings"], "finding_id": finding_id},
    )
    assert resp.status_code == 202
    assert (resp.json()["finding_id"], resp.json()["finding_title"]) == (finding_id, "demo finding")
    finding = (await client.get(f"/api/v1/findings/{finding_id}")).json()
    assert finding["title"] == "demo finding"


async def test_validation(client: AsyncClient, queued: list[str]):
    post = client.post
    assert (await post("/api/v1/chat/messages", json={"question": "x", "scopes": []})).status_code == 422
    assert (await post("/api/v1/chat/messages", json={"question": "x", "scopes": ["weather"]})).status_code == 422
    assert (await post("/api/v1/chat/messages", json={"question": "   ", "scopes": ["agents"]})).status_code == 422
    resp = await post("/api/v1/chat/messages", json={"question": "x", "scopes": ["agents"], "finding_id": "nope"})
    assert resp.status_code == 404
    resp = await post("/api/v1/chat/messages", json={"question": "x", "scopes": ["agents"], "conversation_id": "nope"})
    assert resp.status_code == 404
    assert queued == []


async def test_long_questions_get_a_short_title(client: AsyncClient, queued: list[str]):
    question = "Why " + "really " * 30 + "?"
    message = (await client.post("/api/v1/chat/messages", json={"question": question, "scopes": ["agents"]})).json()
    [conversation] = (await client.get("/api/v1/chat/conversations")).json()
    assert conversation["id"] == message["conversation_id"]
    assert len(conversation["title"]) == chat_route.TITLE_CHARS and conversation["title"].endswith("…")


async def test_deleting_a_conversation_removes_its_messages(client: AsyncClient, queued: list[str]):
    message = (await client.post("/api/v1/chat/messages", json={"question": "a", "scopes": ["agents"]})).json()
    resp = await client.delete(f"/api/v1/chat/conversations/{message['conversation_id']}")
    assert resp.status_code == 204
    assert (await client.get("/api/v1/chat/conversations")).json() == []
    async with async_session_maker() as session:
        assert await session.get(ChatMessage, message["id"]) is None
    assert (await client.delete(f"/api/v1/chat/conversations/{message['conversation_id']}")).status_code == 404


async def test_a_question_that_cannot_be_queued_is_marked_failed(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
):
    def broker_down(_mid: str) -> None:
        raise ConnectionError("redis unreachable")

    monkeypatch.setattr(chat_route.answer_chat_message_task, "delay", broker_down)
    resp = await client.post("/api/v1/chat/messages", json={"question": "a", "scopes": ["agents"]})
    assert resp.status_code == 202
    assert resp.json()["status"] == "error" and "ConnectionError" in resp.json()["error"]
