"""Live, read-only reads against the default StriimWatcher warehouse, for the
screens that show current state rather than findings (Pipelines,
Connectors). Every query still goes through the adapter's SELECT-only SQL
guard.

Results are cached briefly per data source: the UI polls these, and against
BigQuery every uncached poll is a billed query.
"""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from typing import Any

from appdb.models import DataSource
from appdb.security import decrypt_secret
from connectors.base import DataSourceAdapter
from connectors.diagnostics import explain
from connectors.registry import create_adapter
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

CACHE_TTL_SECONDS = 60
_cache: dict[tuple[Any, ...], tuple[float, Any]] = {}


async def default_data_source(db: AsyncSession) -> DataSource:
    data_source = (
        await db.execute(select(DataSource).where(DataSource.is_default.is_(True)))
    ).scalars().first()
    if data_source is None:
        raise HTTPException(
            status_code=409,
            detail="No default data source is configured — add one in Settings → Data sources.",
        )
    return data_source


def build_adapter(data_source: DataSource) -> DataSourceAdapter:
    config = {**data_source.config, "credentials": decrypt_secret(data_source.credentials_encrypted)}
    return create_adapter(data_source.kind, config)


async def cached[T](
    data_source: DataSource, key: tuple[Any, ...], producer: Callable[[], Awaitable[T]]
) -> T:
    # updated_at in the key: editing the data source invalidates its entries.
    full_key = (data_source.id, data_source.updated_at, *key)
    hit = _cache.get(full_key)
    if hit is not None and time.monotonic() - hit[0] < CACHE_TTL_SECONDS:
        return hit[1]  # type: ignore[no-any-return]
    try:
        value = await producer()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Warehouse query failed: {explain(data_source.kind, data_source.config, exc)}",
        ) from exc
    _cache[full_key] = (time.monotonic(), value)
    return value


def clear_cache() -> None:
    _cache.clear()
