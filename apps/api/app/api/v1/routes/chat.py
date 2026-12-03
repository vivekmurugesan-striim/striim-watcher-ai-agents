from __future__ import annotations

import logging

from appdb import get_db
from appdb.models import ChatConversation, ChatMessage, Finding
from fastapi import APIRouter, Depends, HTTPException, Response
from orchestrator.chat_tasks import answer_chat_message as answer_chat_message_task
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.chat import ChatConversationRead, ChatMessageCreate, ChatMessageRead

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/chat", tags=["chat"])

TITLE_CHARS = 80


async def _conversation_or_404(db: AsyncSession, conversation_id: str) -> ChatConversation:
    conversation = await db.get(ChatConversation, conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="conversation not found")
    return conversation


async def _to_read(db: AsyncSession, messages: list[ChatMessage]) -> list[ChatMessageRead]:
    finding_ids = {m.finding_id for m in messages if m.finding_id}
    titles: dict[str, str] = {}
    if finding_ids:
        rows = await db.execute(select(Finding.id, Finding.title).where(Finding.id.in_(finding_ids)))
        titles = {finding_id: title for finding_id, title in rows}
    return [
        ChatMessageRead.model_validate(m).model_copy(update={"finding_title": titles.get(m.finding_id or "")})
        for m in messages
    ]


@router.get("/conversations", response_model=list[ChatConversationRead])
async def list_conversations(db: AsyncSession = Depends(get_db)) -> list[ChatConversation]:
    rows = await db.execute(
        select(ChatConversation).order_by(ChatConversation.updated_at.desc()).limit(50)
    )
    return list(rows.scalars())


@router.get("/conversations/{conversation_id}/messages", response_model=list[ChatMessageRead])
async def list_messages(conversation_id: str, db: AsyncSession = Depends(get_db)) -> list[ChatMessageRead]:
    await _conversation_or_404(db, conversation_id)
    rows = await db.execute(
        select(ChatMessage)
        .where(ChatMessage.conversation_id == conversation_id)
        .order_by(ChatMessage.created_at)
    )
    return await _to_read(db, list(rows.scalars()))


@router.delete("/conversations/{conversation_id}", status_code=204)
async def delete_conversation(conversation_id: str, db: AsyncSession = Depends(get_db)) -> Response:
    conversation = await _conversation_or_404(db, conversation_id)
    await db.delete(conversation)
    await db.commit()
    return Response(status_code=204)


@router.post("/messages", response_model=ChatMessageRead, status_code=202)
async def ask(payload: ChatMessageCreate, db: AsyncSession = Depends(get_db)) -> ChatMessageRead:
    """Queues a question (starting a conversation if none is given). A worker
    answers it from the selected topics' data; poll the conversation's
    messages for the answer."""
    if payload.finding_id is not None and await db.get(Finding, payload.finding_id) is None:
        raise HTTPException(status_code=404, detail="finding not found")
    if payload.conversation_id is None:
        title = payload.question if len(payload.question) <= TITLE_CHARS else payload.question[: TITLE_CHARS - 1] + "…"
        conversation = ChatConversation(title=title)
        db.add(conversation)
        await db.flush()
    else:
        conversation = await _conversation_or_404(db, payload.conversation_id)
        pending = await db.execute(
            select(ChatMessage.id).where(
                ChatMessage.conversation_id == conversation.id, ChatMessage.status == "pending"
            )
        )
        if pending.first() is not None:
            raise HTTPException(status_code=409, detail="Wait for the previous answer before asking again.")

    message = ChatMessage(
        conversation_id=conversation.id,
        question=payload.question,
        scopes=list(payload.scopes),
        finding_id=payload.finding_id,
        status="pending",
        evidence={},
    )
    db.add(message)
    await db.commit()
    await db.refresh(message)
    try:
        answer_chat_message_task.delay(message.id)
    except Exception as exc:
        logger.warning("couldn't queue chat message %s", message.id, exc_info=True)
        message.status = "error"
        message.error = f"couldn't queue the question for a worker: {type(exc).__name__}"
        await db.commit()
        await db.refresh(message)
    [read] = await _to_read(db, [message])
    return read
