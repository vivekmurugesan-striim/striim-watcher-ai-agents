from __future__ import annotations

from fastapi import APIRouter, Depends
from redis.asyncio import from_url as redis_from_url
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.db import get_db

router = APIRouter(tags=["health"])


@router.get("/ping")
async def ping() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/healthz/db")
async def healthz_db(db: AsyncSession = Depends(get_db)) -> dict[str, str]:
    await db.execute(text("SELECT 1"))
    return {"status": "ok", "component": "appdb"}


@router.get("/healthz/redis")
async def healthz_redis() -> dict[str, str]:
    client = redis_from_url(get_settings().redis_url)
    try:
        await client.ping()
    finally:
        await client.aclose()
    return {"status": "ok", "component": "redis"}
