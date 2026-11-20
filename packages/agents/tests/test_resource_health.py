"""Tests the Resource Health Agent against a real PostgreSQL table shaped
like StriimWatcher's ``striim_mon_node_cluster`` — real SQL, a real adapter,
a real (parameterized, schema-set-via-search_path) query; only the LLM
phrasing step is a double (see fakes.FakeModelRouter)."""

from __future__ import annotations

import os
import uuid
from datetime import UTC, datetime, timedelta

import asyncpg
import pytest
from connectors.postgres import PostgresAdapter

from sw_agents.base import AgentContext
from sw_agents.builtin.resource_health import ResourceHealthAgent
from tests.fakes import FakeModelRouter

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.skipif(
        not os.environ.get("PGHOST"),
        reason="set PGHOST (and PGPORT/PGDATABASE/PGUSER/PGPASSWORD) to run these",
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


async def _raw_connection() -> asyncpg.Connection:
    env = _pg_env()
    return await asyncpg.connect(
        host=env["host"], port=int(env["port"]), database=env["database"], user=env["user"], password=env["password"]
    )


async def _seeded_schema(rows: list[tuple]) -> str:
    """Creates a fresh schema holding a striim_mon_node_cluster table seeded
    with `rows`, under a name unique to this call so tests never collide."""
    conn = await _raw_connection()
    schema = f"rh_test_{uuid.uuid4().hex[:8]}"
    await conn.execute(f"CREATE SCHEMA {schema}")
    await conn.execute(
        f"CREATE TABLE {schema}.striim_mon_node_cluster "
        "(nodename text, striimversion text, freemem text, cpurate double precision, "
        "batchdate timestamptz)"
    )
    if rows:
        await conn.executemany(
            f"INSERT INTO {schema}.striim_mon_node_cluster "
            "(nodename, striimversion, freemem, cpurate, batchdate) VALUES ($1, $2, $3, $4, $5)",
            rows,
        )
    await conn.close()
    return schema


async def _drop_schema(schema: str) -> None:
    conn = await _raw_connection()
    await conn.execute(f"DROP SCHEMA {schema} CASCADE")
    await conn.close()


def _adapter_config(schema: str) -> dict:
    env = _pg_env()
    return {
        "host": env["host"],
        "port": int(env["port"]),
        "database": env["database"],
        "user": env["user"],
        "credentials": env["password"],
        "schema": schema,
    }


async def _run_against(schema: str, model_router: FakeModelRouter, **params):
    adapter = PostgresAdapter(config=_adapter_config(schema))
    ctx = AgentContext(data_source=adapter, model_router=model_router, params=params)
    return await ResourceHealthAgent().run(ctx)


# node-1: high CPU (triggers critical) and falling to a critically low free
# memory, on an older Striim version. node-2: normal CPU, ample and stable
# free memory, on a newer version — together these also exercise the
# version-skew detection, and prove node-2 produces no finding of its own.
_now = datetime.now(UTC)
_HEALTH_ISSUES_ROWS = [
    ("node-1", "5.2.4", "2.0 GB", 820.0, _now - timedelta(minutes=60)),
    ("node-1", "5.2.4", "0.8 GB", 850.0, _now - timedelta(minutes=30)),
    ("node-1", "5.2.4", "0.2 GB", 900.0, _now - timedelta(minutes=5)),
    ("node-2", "5.2.5", "4.0 GB", 150.0, _now - timedelta(minutes=60)),
    ("node-2", "5.2.5", "4.1 GB", 140.0, _now - timedelta(minutes=30)),
    ("node-2", "5.2.5", "3.9 GB", 160.0, _now - timedelta(minutes=5)),
]

_CANNED_RESPONSE = (
    "1. SUMMARY: CPU is critically high on node-1.\n"
    "ACTION: Investigate what is consuming CPU on node-1.\n"
    "2. SUMMARY: Free memory is critically low on node-1.\n"
    "ACTION: Free up memory or scale node-1.\n"
    "3. SUMMARY: Nodes are running different Striim versions.\n"
    "ACTION: Align all nodes to the same version.\n"
)


async def test_detects_high_cpu_low_memory_and_version_skew():
    schema = await _seeded_schema(_HEALTH_ISSUES_ROWS)
    try:
        router = FakeModelRouter(response_text=_CANNED_RESPONSE)
        findings = await _run_against(schema, router)

        assert len(findings) == 3
        titles = [f.title for f in findings]
        assert any("sustained high CPU" in t and "node-1" in t for t in titles)
        assert any("critical free memory" in t and "node-1" in t for t in titles)
        assert any("different Striim versions" in t for t in titles)

        cpu_finding = next(f for f in findings if "sustained high CPU" in f.title)
        assert cpu_finding.severity == "critical"
        assert cpu_finding.summary == "CPU is critically high on node-1."
        assert cpu_finding.recommended_action == "Investigate what is consuming CPU on node-1."
        assert cpu_finding.evidence["avg_cpurate"] == pytest.approx(857.0, abs=1.0)

        # node-2 (normal) must not have produced any finding of its own.
        assert not any("node-2" in t for t in titles)

        assert len(router.calls) == 1  # one batched call, not one per detection
    finally:
        await _drop_schema(schema)


async def test_no_detections_means_no_llm_call_and_no_findings():
    schema = await _seeded_schema([("node-1", "5.2.4", "4.0 GB", 100.0, _now)])
    try:
        router = FakeModelRouter(response_text="should never be read")
        findings = await _run_against(schema, router)

        assert findings == []
        assert router.calls == []
    finally:
        await _drop_schema(schema)


async def test_llm_failure_falls_back_to_raw_description():
    schema = await _seeded_schema(_HEALTH_ISSUES_ROWS)
    try:
        router = FakeModelRouter(raise_error=RuntimeError("model API is down"))
        findings = await _run_against(schema, router)

        assert len(findings) == 3
        cpu_finding = next(f for f in findings if "sustained high CPU" in f.title)
        assert "averaged" in cpu_finding.summary  # raw_description fallback, not the canned response
        assert cpu_finding.severity == "critical"
    finally:
        await _drop_schema(schema)
