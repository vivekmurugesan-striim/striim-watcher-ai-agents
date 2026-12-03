from __future__ import annotations

import logging

from appdb import get_db
from appdb.models import Finding, FindingQuestion
from appdb.models.finding import OPEN_FINDING_STATUSES
from fastapi import APIRouter, Depends, HTTPException, Query
from orchestrator.tasks import answer_question as answer_question_task
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.finding import (
    FindingKind,
    FindingQuestionCreate,
    FindingQuestionRead,
    FindingRead,
    FindingsSummary,
    FindingUpdate,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/findings", tags=["findings"])


@router.get("", response_model=list[FindingRead])
async def list_findings(
    severity: str | None = Query(default=None),
    status: list[str] | None = Query(default=None),
    entity_type: list[str] | None = Query(default=None),
    agent_id: str | None = Query(default=None),
    kind: FindingKind | None = Query(default=None),
    limit: int = Query(default=50, le=500),
    db: AsyncSession = Depends(get_db),
) -> list[Finding]:
    query = select(Finding).order_by(Finding.last_seen_at.desc(), Finding.created_at.desc()).limit(limit)
    if severity is not None:
        query = query.where(Finding.severity == severity)
    if status:
        query = query.where(Finding.status.in_(status))
    if entity_type:
        query = query.where(Finding.entity_type.in_(entity_type))
    if agent_id is not None:
        query = query.where(Finding.agent_id == agent_id)
    if kind is not None:
        query = query.where(Finding.kind == kind)
    return list((await db.execute(query)).scalars())


@router.get("/summary", response_model=FindingsSummary)
async def findings_summary(db: AsyncSession = Depends(get_db)) -> FindingsSummary:
    """Counts of open (not yet resolved) findings, for dashboard tiles."""
    rows = await db.execute(
        select(Finding.agent_id, Finding.severity, Finding.entity_type, Finding.kind, func.count())
        .where(Finding.status.in_(OPEN_FINDING_STATUSES))
        .group_by(Finding.agent_id, Finding.severity, Finding.entity_type, Finding.kind)
    )
    by_severity: dict[str, int] = {"critical": 0, "warning": 0, "info": 0}
    by_entity_type: dict[str, int] = {}
    by_kind: dict[str, int] = {"alert": 0, "insight": 0}
    by_agent: dict[str, dict[str, int]] = {}
    for agent_id, severity, entity_type, kind, count in rows:
        by_severity[severity] = by_severity.get(severity, 0) + count
        by_entity_type[entity_type] = by_entity_type.get(entity_type, 0) + count
        by_kind[kind] = by_kind.get(kind, 0) + count
        agent_counts = by_agent.setdefault(agent_id, {"critical": 0, "warning": 0, "info": 0})
        agent_counts[severity] = agent_counts.get(severity, 0) + count
    return FindingsSummary(
        open_by_severity=by_severity,
        open_by_entity_type=by_entity_type,
        open_by_kind=by_kind,
        open_by_agent=by_agent,
    )


@router.get("/{finding_id}", response_model=FindingRead)
async def get_finding(finding_id: str, db: AsyncSession = Depends(get_db)) -> Finding:
    return await _finding_or_404(db, finding_id)


@router.patch("/{finding_id}", response_model=FindingRead)
async def update_finding(
    finding_id: str, payload: FindingUpdate, db: AsyncSession = Depends(get_db)
) -> Finding:
    finding = await db.get(Finding, finding_id)
    if finding is None:
        raise HTTPException(status_code=404, detail="finding not found")
    finding.status = payload.status
    await db.commit()
    await db.refresh(finding)
    return finding


async def _finding_or_404(db: AsyncSession, finding_id: str) -> Finding:
    finding = await db.get(Finding, finding_id)
    if finding is None:
        raise HTTPException(status_code=404, detail="finding not found")
    return finding


@router.get("/{finding_id}/questions", response_model=list[FindingQuestionRead])
async def list_questions(finding_id: str, db: AsyncSession = Depends(get_db)) -> list[FindingQuestion]:
    await _finding_or_404(db, finding_id)
    rows = await db.execute(
        select(FindingQuestion)
        .where(FindingQuestion.finding_id == finding_id)
        .order_by(FindingQuestion.created_at)
    )
    return list(rows.scalars())


@router.post("/{finding_id}/questions", response_model=FindingQuestionRead, status_code=202)
async def ask_question(
    finding_id: str, payload: FindingQuestionCreate, db: AsyncSession = Depends(get_db)
) -> FindingQuestion:
    """Queues a follow-up question about this finding. A worker answers it
    (querying the warehouse as needed); poll the list endpoint for the
    answer."""
    await _finding_or_404(db, finding_id)
    question = FindingQuestion(
        finding_id=finding_id, question=payload.question.strip(), status="pending", evidence={}
    )
    db.add(question)
    await db.commit()
    await db.refresh(question)
    try:
        answer_question_task.delay(question.id)
    except Exception as exc:
        logger.warning("couldn't queue question %s", question.id, exc_info=True)
        question.status = "error"
        question.error = f"couldn't queue the question for a worker: {type(exc).__name__}"
        await db.commit()
        await db.refresh(question)
    return question

