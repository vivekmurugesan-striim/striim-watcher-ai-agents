"""Integration tests against a real PostgreSQL server.

Skipped unless PGHOST is set — locally that means no database is required to
run the rest of the suite; in CI, the workflow points these at a Postgres
service container via the standard libpq PG* environment variables.
"""

from __future__ import annotations

import os
import uuid
from datetime import UTC, datetime

import asyncpg
import pytest

from connectors.postgres import PostgresAdapter

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.skipif(
        not os.environ.get("PGHOST"),
        reason="set PGHOST (and PGPORT/PGDATABASE/PGUSER/PGPASSWORD) to run Postgres integration tests",
    ),
]


def _pg_env() -> dict[str, str]:
    return {
        "host": os.environ["PGHOST"],
        "port": os.environ.get("PGPORT", "5432"),
        "database": os.environ.get("PGDATABASE", "postgres"),
        "user": os.environ.get("PGUSER", "postgres"),
        "password": os.environ.get("PGPASSWORD", ""),
    }


def _config() -> dict:
    env = _pg_env()
    return {
        "host": env["host"],
        "port": int(env["port"]),
        "database": env["database"],
        "user": env["user"],
        "credentials": env["password"],
        "schema": "public",
    }


async def _raw_connection() -> asyncpg.Connection:
    env = _pg_env()
    return await asyncpg.connect(
        host=env["host"], port=int(env["port"]), database=env["database"], user=env["user"], password=env["password"]
    )


@pytest.fixture
async def seeded_table():
    conn = await _raw_connection()
    # Prefixed to satisfy the SQL guard's allowlist, like a real mon.striim_mon_* table.
    table_name = f"striim_mon_test_{uuid.uuid4().hex[:8]}"
    await conn.execute(f"CREATE TABLE {table_name} (id int, appname text)")
    await conn.execute(f"INSERT INTO {table_name} VALUES (1, 'demo')")
    try:
        yield table_name
    finally:
        await conn.execute(f"DROP TABLE {table_name}")
        await conn.close()


async def test_connection_succeeds_against_a_real_server():
    await PostgresAdapter(config=_config()).test_connection()


async def test_run_query_reads_real_rows(seeded_table: str):
    result = await PostgresAdapter(config=_config()).run_query(f"SELECT * FROM {seeded_table}")
    assert result.row_count == 1
    assert result.rows[0]["appname"] == "demo"


async def test_timestamps_come_back_as_utc(seeded_table: str):
    """StriimWatcher's DDL uses TIMESTAMP (no zone) holding UTC. Returning it
    zone-aware keeps the API from serializing a bare time the browser would
    read as local time."""
    result = await PostgresAdapter(config=_config()).run_query(
        f"SELECT TIMESTAMP '2026-01-02 03:04:05' AS batchdate, "
        f"TIMESTAMPTZ '2026-01-02 03:04:05+00' AS aware, appname FROM {seeded_table}"
    )
    row = result.rows[0]
    assert row["batchdate"] == datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
    assert row["aware"] == datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
    assert row["appname"] == "demo"


async def test_run_query_respects_row_limit(seeded_table: str):
    conn = await _raw_connection()
    await conn.executemany(f"INSERT INTO {seeded_table} VALUES ($1, 'demo')", [(i,) for i in range(2, 20)])
    await conn.close()

    result = await PostgresAdapter(config=_config()).run_query(f"SELECT * FROM {seeded_table}", row_limit=5)
    assert result.row_count == 5


async def test_list_tables_finds_the_seeded_table(seeded_table: str):
    tables = await PostgresAdapter(config=_config()).list_tables()
    assert seeded_table in tables


async def test_unqualified_table_names_resolve_via_the_configured_schema():
    """search_path is set from config["schema"] on every connection, so agent
    SQL never has to hardcode a schema name that may differ per data source."""
    conn = await _raw_connection()
    schema = f"striim_mon_test_schema_{uuid.uuid4().hex[:8]}"
    table_name = f"striim_mon_test_{uuid.uuid4().hex[:8]}"
    await conn.execute(f"CREATE SCHEMA {schema}")
    await conn.execute(f"CREATE TABLE {schema}.{table_name} (id int, appname text)")
    await conn.execute(f"INSERT INTO {schema}.{table_name} VALUES (1, 'in-custom-schema')")
    try:
        adapter = PostgresAdapter(config={**_config(), "schema": schema})
        result = await adapter.run_query(f"SELECT * FROM {table_name}")  # no schema qualifier
        assert result.row_count == 1
        assert result.rows[0]["appname"] == "in-custom-schema"
    finally:
        await conn.execute(f"DROP SCHEMA {schema} CASCADE")
        await conn.close()
