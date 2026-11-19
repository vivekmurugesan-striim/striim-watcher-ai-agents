"""Read-only adapter over a PostgreSQL-based StriimWatcher monitoring warehouse.

``config`` (merged with the decrypted credential by the caller before
construction) is expected to carry: ``host``, ``port`` (default 5432),
``database``, ``user``, ``schema`` (default ``"mon"`` — used only by
:meth:`list_tables`), and ``credentials`` (the connection password).
"""

from __future__ import annotations

import time

import asyncpg

from connectors.base import DataSourceAdapter
from connectors.sql_guard import validate_select_only
from connectors.types import QueryResult


class PostgresAdapter(DataSourceAdapter):
    @property
    def dialect(self) -> str:
        return "postgres"

    async def _connect(self) -> asyncpg.Connection:
        return await asyncpg.connect(
            host=self.config["host"],
            port=self.config.get("port", 5432),
            database=self.config["database"],
            user=self.config["user"],
            password=self.config.get("credentials"),
            timeout=10,
        )

    async def test_connection(self) -> None:
        conn = await self._connect()
        try:
            await conn.fetchval("SELECT 1")
        finally:
            await conn.close()

    async def run_query(
        self,
        sql: str,
        *,
        row_limit: int = 10_000,
        timeout_seconds: int = 30,
        max_bytes_scanned: int | None = None,
    ) -> QueryResult:
        # PostgreSQL has no equivalent to BigQuery's bytes-scanned dry run; the row
        # cap and statement timeout below are this adapter's cost guard instead.
        validate_select_only(sql, dialect=self.dialect)

        start = time.monotonic()
        conn = await self._connect()
        try:
            await conn.execute(f"SET statement_timeout = {int(timeout_seconds * 1000)}")
            async with conn.transaction():
                cursor = await conn.cursor(sql)
                records = await cursor.fetch(row_limit)
        finally:
            await conn.close()

        columns = list(records[0].keys()) if records else []
        duration_ms = int((time.monotonic() - start) * 1000)
        return QueryResult(
            columns=columns,
            rows=[dict(r) for r in records],
            row_count=len(records),
            bytes_scanned=None,
            duration_ms=duration_ms,
        )

    async def list_tables(self) -> list[str]:
        schema = self.config.get("schema", "mon")
        conn = await self._connect()
        try:
            records = await conn.fetch(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = $1 ORDER BY table_name",
                schema,
            )
        finally:
            await conn.close()
        return [r["table_name"] for r in records]
