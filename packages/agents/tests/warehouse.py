"""Seeds a throwaway PostgreSQL schema with tables shaped like StriimWatcher's
own DDL — camelCase column names left unquoted (so PostgreSQL folds them to
lowercase, exactly as in a real deployment) and ``TIMESTAMP`` without time
zone — so agents run their real SQL through a real ``PostgresAdapter``."""

from __future__ import annotations

import os
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import asyncpg
from connectors.postgres import PostgresAdapter

#: Column definitions copied from StriimWatcher's DDL/PostgreSQL/tables/*.sql
#: (trimmed to the columns the agents and API read).
STRIIM_TABLES: dict[str, str] = {
    "striim_mon_appdetail": (
        "batchdate TIMESTAMP, appName TEXT, appStatus TEXT, totalInput BIGINT, totalOutput BIGINT, "
        "isBackpressured BOOLEAN, isRecoveryEnabled BOOLEAN, deploymentOn TEXT, latestActivity TIMESTAMP"
    ),
    "striim_mon_lee": (
        "batchdate TIMESTAMP, sourceApp TEXT, sourceName TEXT, sourceType TEXT, targetApp TEXT, "
        "targetName TEXT, targetType TEXT, avgLEE NUMERIC, maxLEE NUMERIC"
    ),
    "striim_mon_checkpoint_history": "batchdate TIMESTAMP, appName TEXT, checkpointRecordedTime TIMESTAMP",
    "striim_mon_table_comparison": (
        "batchdate TIMESTAMP, appName TEXT, sourceName TEXT, targetName TEXT, diffNumOfInserts BIGINT, "
        "diffNumOfUpdates BIGINT, diffNumOfDeletes BIGINT, diffNumOfPkupdates BIGINT"
    ),
    "striim_mon_source_information": (
        "batchdate TIMESTAMP, appName TEXT, componentName TEXT, sourceRate BIGINT, cpuRate DOUBLE PRECISION, "
        "readLag BIGINT, sourceFreshnessMinutes BIGINT"
    ),
    "striim_mon_target_information": (
        "batchdate TIMESTAMP, appName TEXT, componentName TEXT, targetRate DOUBLE PRECISION, "
        "cpuRate DOUBLE PRECISION, discardedEventCount BIGINT"
    ),
    "striim_mon_ojet_metrics": "batchdate TIMESTAMP, appname TEXT, componentname TEXT, txnspillingtodisk BOOLEAN",
    "striim_mon_ojet_ext_metrics": (
        "batchdate TIMESTAMP, appname TEXT, componentname TEXT, logminerused TEXT, logminermax TEXT, "
        "captureused TEXT, captureallocated TEXT, applyused TEXT, applyallocated TEXT, streamsused TEXT, "
        "streamsallocated TEXT"
    ),
    "striim_mon_log_watcher": (
        "batchdate TIMESTAMP, log_date TIMESTAMP, server TEXT, appName TEXT, log_level TEXT, "
        "message TEXT, contextbuffertext TEXT"
    ),
    "striim_mon_node_cluster": (
        "batchdate TIMESTAMP, nodename TEXT, striimversion TEXT, freemem TEXT, cpurate NUMERIC, uptime TEXT"
    ),
    "striim_mon_oracle_open_trx": (
        "batchdate TIMESTAMP, appName TEXT, componentName TEXT, transactionId TEXT, numOfOps TEXT"
    ),
}


def pg_env() -> dict[str, Any]:
    return {
        "host": os.environ["PGHOST"],
        "port": int(os.environ.get("PGPORT", "5432")),
        "database": os.environ.get("PGDATABASE", "postgres"),
        "user": os.environ.get("PGUSER", "postgres"),
        "password": os.environ.get("PGPASSWORD", ""),
    }


#: The newest poll in seeded data, on a whole minute and naive UTC like a
#: real StriimWatcher TIMESTAMP column.
NOW = datetime.now(UTC).replace(second=0, microsecond=0, tzinfo=None)


def ago(minutes: float) -> datetime:
    return NOW - timedelta(minutes=minutes)


async def seed(tables: dict[str, list[dict[str, Any]]]) -> str:
    """Creates a uniquely named schema with each listed table (always created,
    even with no rows) and returns its name."""
    env = pg_env()
    conn = await asyncpg.connect(**env)
    schema = f"sw_test_{uuid.uuid4().hex[:8]}"
    try:
        await conn.execute(f"CREATE SCHEMA {schema}")
        for table, rows in tables.items():
            await conn.execute(f"CREATE TABLE {schema}.{table} ({STRIIM_TABLES[table]})")
            for row in rows:
                columns = list(row)
                placeholders = ", ".join(f"${i + 1}" for i in range(len(columns)))
                await conn.execute(
                    f"INSERT INTO {schema}.{table} ({', '.join(columns)}) VALUES ({placeholders})",
                    *row.values(),
                )
    finally:
        await conn.close()
    return schema


async def drop(schema: str) -> None:
    conn = await asyncpg.connect(**pg_env())
    try:
        await conn.execute(f"DROP SCHEMA {schema} CASCADE")
    finally:
        await conn.close()


def adapter_for(schema: str) -> PostgresAdapter:
    env = pg_env()
    return PostgresAdapter(
        config={
            "host": env["host"],
            "port": env["port"],
            "database": env["database"],
            "user": env["user"],
            "credentials": env["password"],
            "schema": schema,
        }
    )
