"""/pipelines and /connectors/usage against a real StriimWatcher-shaped
schema, seeded on the same PostgreSQL server the app DB tests use and
registered as the default data source."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import asyncpg
import pytest
from appdb import async_session_maker, get_settings
from appdb.models import DataSource
from appdb.security import encrypt_secret
from httpx import AsyncClient
from sqlalchemy.engine import make_url

from app.warehouse import clear_cache

pytestmark = pytest.mark.asyncio

NOW = datetime.now(UTC).replace(second=0, microsecond=0, tzinfo=None)

TABLES = {
    "striim_mon_appdetail": (
        (
            "batchdate TIMESTAMP, appName TEXT, appStatus TEXT, totalInput BIGINT, totalOutput BIGINT, "
            "isBackpressured BOOLEAN, deploymentOn TEXT, latestActivity TIMESTAMP"
        ),
        [
            *[(NOW - timedelta(minutes=m), "admin.Orders", "RUNNING", 1000 - m, 900 - m, False, "node-1", NOW)
              for m in (0, 5, 10)],
            (NOW, "admin.Billing", "CRASH", 50, 40, False, "node-2", NOW - timedelta(hours=1)),
            (NOW - timedelta(minutes=30), "admin.Retired", "RUNNING", 1, 1, False, "node-1", NOW),
            # Real StriimWatcher data has rows with no app name; they must be skipped, not 502.
            (NOW, None, "RUNNING", 0, 0, False, None, None),
        ],
    ),
    "striim_mon_lee": (
        (
            "batchdate TIMESTAMP, sourceApp TEXT, sourceName TEXT, sourceType TEXT, targetApp TEXT, "
            "targetName TEXT, targetType TEXT, avgLEE NUMERIC"
        ),
        [
            *[(NOW - timedelta(minutes=m), "admin.Orders", "OraSrc", "OracleReader", "admin.Orders",
               "BqTgt", "BigQueryWriter", 120_000 + m * 1000) for m in (0, 5, 10)],
            (NOW, "admin.Orders", "OraSrc", "OracleReader", "admin.Orders", "KafkaTgt", "KafkaWriter", 30_000),
            (NOW, "admin.Billing", "PgSrc", "PostgreSQLReader", "admin.Billing", "BqTgt2", "BigQueryWriter", None),
            (NOW, None, None, "MysqlReader", None, None, "KafkaWriter", 1000),
        ],
    ),
    "striim_mon_source_information": (
        (
            "batchdate TIMESTAMP, appName TEXT, componentName TEXT, sourceRate BIGINT, "
            "cpuRate DOUBLE PRECISION, readLag BIGINT, sourceFreshnessMinutes BIGINT"
        ),
        [(NOW, "admin.Orders", "OraSrc", 250, 0.5, 90_000, 1), (NOW, None, None, 0, 0.0, 0, 0)],
    ),
    "striim_mon_target_information": (
        (
            "batchdate TIMESTAMP, appName TEXT, componentName TEXT, targetRate DOUBLE PRECISION, "
            "cpuRate DOUBLE PRECISION, discardedEventCount BIGINT"
        ),
        [(NOW, "admin.Orders", "BqTgt", 240.0, 0.3, 4), (NOW, "admin.Orders", None, 0.0, 0.0, 0)],
    ),
    "striim_mon_node_cluster": (
        "batchdate TIMESTAMP, nodename TEXT, striimversion TEXT, freemem TEXT, cpurate NUMERIC, uptime TEXT",
        [
            *[(NOW - timedelta(minutes=m), "node-1", "5.4.0.2", f"{10 + m / 10}Gb", str(20 + m), "1H")
              for m in (30, 15, 0)],
            (NOW, "node-2", "5.4.0.2", "512Mb", "95", "2H"),
            (NOW, None, None, None, None, None),
        ],
    ),
    "striim_mon_system_configuration": (
        "batchdate TIMESTAMP, configType TEXT, parameterName TEXT, parameterValue TEXT",
        [
            (NOW - timedelta(minutes=15), "MEMORY", "JVM Used Memory (bytes)", "100"),
            (NOW, "MEMORY", "JVM Used Memory (bytes)", "1423752080"),
            (NOW, "DISK_SPACE", "/", '{"usable_bytes": 700, "used_bytes": 300, "total_bytes": 1000}'),
            (NOW, "DISK_SPACE", "/broken", "not json"),
            (NOW, "CONFIG_FILE", "startUp.properties", "x=1"),
        ],
    ),
}


async def _pg_connect() -> asyncpg.Connection:
    url = make_url(get_settings().database_url)
    return await asyncpg.connect(
        host=url.host, port=url.port or 5432, database=url.database, user=url.username, password=url.password
    )


async def _make_default_data_source(schema: str) -> None:
    url = make_url(get_settings().database_url)
    async with async_session_maker() as session:
        session.add(
            DataSource(
                name=f"warehouse-{schema}",
                kind="postgres",
                config={"host": url.host, "port": url.port or 5432, "database": url.database,
                        "user": url.username, "schema": schema},
                credentials_encrypted=encrypt_secret(url.password or ""),
                is_default=True,
            )
        )
        await session.commit()


@pytest.fixture
async def warehouse(client: AsyncClient) -> AsyncIterator[str]:
    clear_cache()
    schema = f"sw_api_test_{uuid.uuid4().hex[:8]}"
    conn = await _pg_connect()
    try:
        await conn.execute(f"CREATE SCHEMA {schema}")
        for table, (columns, rows) in TABLES.items():
            await conn.execute(f"CREATE TABLE {schema}.{table} ({columns})")
            if rows:
                placeholders = ", ".join(f"${i + 1}" for i in range(len(rows[0])))
                await conn.executemany(f"INSERT INTO {schema}.{table} VALUES ({placeholders})", rows)
    finally:
        await conn.close()
    await _make_default_data_source(schema)
    yield schema
    conn = await _pg_connect()
    try:
        await conn.execute(f"DROP SCHEMA {schema} CASCADE")
    finally:
        await conn.close()
    clear_cache()


async def test_pipelines_lists_the_latest_poll_with_paths(client: AsyncClient, warehouse: str):
    resp = await client.get("/api/v1/pipelines")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["unavailable_tables"] == []
    apps: dict[str, Any] = {a["app_name"]: a for a in body["applications"]}
    assert set(apps) == {"admin.Orders", "admin.Billing"}  # admin.Retired isn't in the latest poll

    orders = apps["admin.Orders"]
    assert (orders["status"], orders["total_input"], orders["total_output"]) == ("RUNNING", 1000, 900)
    paths = {p["target_name"]: p for p in orders["paths"]}
    assert paths["BqTgt"]["avg_lee_minutes"] == 2.0
    assert paths["KafkaTgt"]["target_type"] == "KafkaWriter"
    assert apps["admin.Billing"]["status"] == "CRASH"
    assert apps["admin.Billing"]["paths"][0]["avg_lee_minutes"] is None


async def test_pipeline_history_returns_throughput_and_latency_series(client: AsyncClient, warehouse: str):
    resp = await client.get("/api/v1/pipelines/admin.Orders/history?hours=1")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert [p["total_input"] for p in body["throughput"]] == [990, 995, 1000]
    series = {s["target_name"]: s for s in body["latency"]}
    assert [p["avg_lee_minutes"] for p in series["BqTgt"]["points"]] == [2.17, 2.08, 2.0]


async def test_pipeline_history_rejects_names_it_cannot_safely_query(client: AsyncClient, warehouse: str):
    resp = await client.get("/api/v1/pipelines/admin.Orders' OR '1'='1/history")
    assert resp.status_code == 400
    resp = await client.get("/api/v1/pipelines/admin.Unknown/history")
    assert resp.status_code == 404


async def test_connector_usage_reports_type_share_and_components(client: AsyncClient, warehouse: str):
    resp = await client.get("/api/v1/connectors/usage")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    types = {(t["connector_type"], t["role"]): t for t in body["types"]}
    assert types[("BigQueryWriter", "target")]["component_count"] == 2
    assert types[("BigQueryWriter", "target")]["app_count"] == 2
    assert types[("OracleReader", "source")]["component_count"] == 1

    components = {(c["role"], c["component_name"]): c for c in body["components"]}
    source = components[("source", "OraSrc")]
    assert (source["connector_type"], source["read_lag_minutes"]) == ("OracleReader", 1.5)
    target = components[("target", "BqTgt")]
    assert (target["connector_type"], target["discarded_events"]) == ("BigQueryWriter", 4)


async def test_resources_nodes_reports_series_and_cluster_resources(client: AsyncClient, warehouse: str):
    resp = await client.get("/api/v1/resources/nodes?hours=1")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    nodes = {n["node_name"]: n for n in body["nodes"]}
    assert set(nodes) == {"node-1", "node-2"}
    assert [p["cpu_percent"] for p in nodes["node-1"]["points"]] == [50, 35, 20]
    assert nodes["node-1"]["cpu_percent"] == 20 and nodes["node-1"]["free_mem_bytes"] == 10 * 1024**3
    assert nodes["node-2"]["free_mem_bytes"] == 512 * 1024**2
    assert body["memory"] == [{"name": "JVM Used Memory (bytes)", "value_bytes": 1423752080}]
    assert body["disks"] == [{"mount": "/", "used_bytes": 300, "total_bytes": 1000, "usable_bytes": 700}]


async def test_latency_trend_aggregates_every_path_per_poll(client: AsyncClient, warehouse: str):
    resp = await client.get("/api/v1/pipelines/latency-trend?hours=1")
    assert resp.status_code == 200, resp.text
    points = resp.json()["points"]
    # Latest poll: BqTgt 2 min, KafkaTgt 0.5 min, Billing NULL, unnamed path 1000 ms.
    assert points[-1]["paths"] == 4
    assert points[-1]["max_lee_minutes"] == 2.0
    assert points[-1]["avg_lee_minutes"] == round((120_000 + 30_000 + 1000) / 3 / 60_000, 2)
    assert [p["max_lee_minutes"] for p in points[:-1]] == [2.17, 2.08]


async def test_missing_tables_are_reported_not_errors(client: AsyncClient):
    clear_cache()
    schema = f"sw_api_test_{uuid.uuid4().hex[:8]}"
    conn = await _pg_connect()
    try:
        await conn.execute(f"CREATE SCHEMA {schema}")
    finally:
        await conn.close()
    await _make_default_data_source(schema)
    try:
        body = (await client.get("/api/v1/connectors/usage")).json()
        assert body["types"] == [] and body["components"] == []
        assert set(body["unavailable_tables"]) == {
            "striim_mon_lee", "striim_mon_source_information", "striim_mon_target_information"
        }
        nodes = (await client.get("/api/v1/resources/nodes")).json()
        assert nodes["nodes"] == [] and set(nodes["unavailable_tables"]) == {
            "striim_mon_node_cluster", "striim_mon_system_configuration"
        }
        trend = (await client.get("/api/v1/pipelines/latency-trend")).json()
        assert trend == {"hours": 24, "unavailable_tables": ["striim_mon_lee"], "points": []}
    finally:
        conn = await _pg_connect()
        try:
            await conn.execute(f"DROP SCHEMA {schema} CASCADE")
        finally:
            await conn.close()


async def test_no_default_data_source_is_a_clear_409(client: AsyncClient):
    resp = await client.get("/api/v1/pipelines")
    assert resp.status_code == 409
    assert "Settings" in resp.json()["detail"]
