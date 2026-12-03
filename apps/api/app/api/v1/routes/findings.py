from __future__ import annotations

from appdb import get_db
from appdb.models import Finding
from appdb.models.finding import OPEN_FINDING_STATUSES
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.finding import FindingRead, FindingsSummary, FindingUpdate

router = APIRouter(prefix="/findings", tags=["findings"])


@router.get("", response_model=list[FindingRead])
async def list_findings(
    severity: str | None = Query(default=None),
    status: list[str] | None = Query(default=None),
    entity_type: list[str] | None = Query(default=None),
    agent_id: str | None = Query(default=None),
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
    return list((await db.execute(query)).scalars())


@router.get("/summary", response_model=FindingsSummary)
async def findings_summary(db: AsyncSession = Depends(get_db)) -> FindingsSummary:
    """Counts of open (not yet resolved) findings, for dashboard tiles."""
    rows = await db.execute(
        select(Finding.severity, Finding.entity_type, func.count())
        .where(Finding.status.in_(OPEN_FINDING_STATUSES))
        .group_by(Finding.severity, Finding.entity_type)
    )
    by_severity: dict[str, int] = {"critical": 0, "warning": 0, "info": 0}
    by_entity_type: dict[str, int] = {}
    for severity, entity_type, count in rows:
        by_severity[severity] = by_severity.get(severity, 0) + count
        by_entity_type[entity_type] = by_entity_type.get(entity_type, 0) + count
    return FindingsSummary(open_by_severity=by_severity, open_by_entity_type=by_entity_type)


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
