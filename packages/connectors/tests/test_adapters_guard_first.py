"""Both adapters must validate a query before doing any network/credential work.

These run with no real BigQuery project or PostgreSQL server at all — if the
guard ever moved to *after* a connection attempt, these would hang or raise a
connection error instead of GuardedSqlError, and fail loudly either way.
"""

import pytest

from connectors.bigquery import BigQueryAdapter
from connectors.postgres import PostgresAdapter
from connectors.sql_guard import GuardedSqlError


@pytest.mark.asyncio
async def test_bigquery_adapter_rejects_before_touching_credentials():
    adapter = BigQueryAdapter(config={})  # no project_id/dataset/credentials at all
    with pytest.raises(GuardedSqlError):
        await adapter.run_query("DELETE FROM mon.striim_mon_appdetail")


@pytest.mark.asyncio
async def test_postgres_adapter_rejects_before_connecting():
    adapter = PostgresAdapter(config={})  # no host/database/user at all
    with pytest.raises(GuardedSqlError):
        await adapter.run_query("DROP TABLE mon.striim_mon_appdetail")
