from __future__ import annotations

from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from appdb.config import get_settings

settings = get_settings()

# Explicit (small) pool bounds rather than SQLAlchemy's defaults: this engine is
# created once per *process*, and the Celery worker runs several processes
# (prefork concurrency) that each get their own pool — with the library
# defaults (pool_size=5, max_overflow=10) a handful of worker processes alone
# can exceed Postgres's own max_connections (100 by default). Keep this and
# the worker's `--concurrency` (see docker-compose*.yml) consistent with each
# other if either one changes.
engine = create_async_engine(settings.database_url, pool_pre_ping=True, pool_size=3, max_overflow=2)
async_session_maker = async_sessionmaker(engine, expire_on_commit=False)


class Base(DeclarativeBase):
    """Base for the app's own tables — never the StriimWatcher monitoring warehouse,
    which is only ever reached read-only through ``connectors.DataSourceAdapter``."""


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with async_session_maker() as session:
        yield session
