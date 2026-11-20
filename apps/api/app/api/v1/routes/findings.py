from __future__ import annotations

from appdb import get_db
from appdb.models import Finding
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.finding import FindingRead, FindingUpdate

router = APIRouter(prefix="/findings", tags=["findings"])


@router.get("", response_model=list[FindingRead])
async def list_findings(
    severity: str | None = Query(default=None),
    status: str | None = Query(default=None),
    limit: int = Query(default=50, le=200),
    db: AsyncSession = Depends(get_db),
) -> list[Finding]:
    query = select(Finding).order_by(Finding.created_at.desc()).limit(limit)
    if severity is not None:
        query = query.where(Finding.severity == severity)
    if status is not None:
        query = query.where(Finding.status == status)
    return list((await db.execute(query)).scalars())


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
