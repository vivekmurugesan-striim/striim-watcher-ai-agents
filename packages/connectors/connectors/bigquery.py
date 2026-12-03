"""Read-only adapter over a BigQuery-based StriimWatcher monitoring warehouse.

``config`` (merged with the decrypted credential by the caller before
construction) is expected to carry: ``project_id``, ``dataset`` (the dataset
holding ``striim_mon_*``, e.g. ``striim_watcher_metadata``), and
``credentials`` (the service-account key, as a JSON string).

Every query runs with the configured ``dataset`` as its default dataset, so
agent SQL can reference tables as plain ``striim_mon_node_cluster`` rather
than hardcoding a dataset name — the same query works regardless of which
dataset this warehouse's mon.* tables actually live in (mirrors how
``PostgresAdapter`` sets ``search_path`` for the same reason).

The google-cloud-bigquery client is synchronous, so every call here runs it
in a worker thread via :func:`asyncio.to_thread` rather than blocking the
event loop.
"""

from __future__ import annotations

import asyncio
import json
import time

from google.cloud import bigquery
from google.oauth2 import service_account

from connectors.base import DataSourceAdapter
from connectors.sql_guard import GuardedSqlError, validate_select_only
from connectors.types import QueryResult


class BigQueryAdapter(DataSourceAdapter):
    @property
    def dialect(self) -> str:
        return "bigquery"

    def _client(self) -> bigquery.Client:
        info = json.loads(self.config["credentials"])
        credentials = service_account.Credentials.from_service_account_info(info)
        project_id = self.config.get("project_id") or info.get("project_id")
        return bigquery.Client(project=project_id, credentials=credentials)

    def _default_dataset(self, client: bigquery.Client) -> bigquery.DatasetReference:
        return bigquery.DatasetReference(client.project, self.config["dataset"])

    async def test_connection(self) -> None:
        await asyncio.to_thread(self._test_connection_sync)

    def _test_connection_sync(self) -> None:
        client = self._client()
        client.get_dataset(self.config["dataset"])

    async def run_query(
        self,
        sql: str,
        *,
        row_limit: int = 10_000,
        timeout_seconds: int = 30,
        max_bytes_scanned: int | None = None,
    ) -> QueryResult:
        # Validated before any client/network work — a disallowed statement never
        # reaches BigQuery, let alone spends a dry-run or a real query against it.
        validate_select_only(sql, dialect=self.dialect)
        return await asyncio.to_thread(
            self._run_query_sync, sql, row_limit, timeout_seconds, max_bytes_scanned
        )

    def _run_query_sync(
        self,
        sql: str,
        row_limit: int,
        timeout_seconds: int,
        max_bytes_scanned: int | None,
    ) -> QueryResult:
        client = self._client()
        default_dataset = self._default_dataset(client)

        if max_bytes_scanned is not None:
            dry_run_job = client.query(
                sql,
                job_config=bigquery.QueryJobConfig(
                    dry_run=True, use_query_cache=False, default_dataset=default_dataset
                ),
            )
            if dry_run_job.total_bytes_processed > max_bytes_scanned:
                raise GuardedSqlError(
                    f"query would scan {dry_run_job.total_bytes_processed} bytes, "
                    f"exceeding the {max_bytes_scanned} byte budget"
                )

        start = time.monotonic()
        job = client.query(sql, job_config=bigquery.QueryJobConfig(default_dataset=default_dataset))
        result = job.result(timeout=timeout_seconds, max_results=row_limit)
        rows = [dict(row.items()) for row in result]
        duration_ms = int((time.monotonic() - start) * 1000)

        return QueryResult(
            columns=[f.name for f in result.schema],
            rows=rows,
            row_count=len(rows),
            bytes_scanned=job.total_bytes_processed,
            duration_ms=duration_ms,
        )

    async def list_tables(self) -> list[str]:
        return await asyncio.to_thread(self._list_tables_sync)

    def _list_tables_sync(self) -> list[str]:
        client = self._client()
        dataset = self.config["dataset"]
        return [f"{dataset}.{t.table_id}" for t in client.list_tables(dataset)]

    async def describe_table(self, table: str) -> list[tuple[str, str]]:
        return await asyncio.to_thread(self._describe_table_sync, table)

    def _describe_table_sync(self, table: str) -> list[tuple[str, str]]:
        from google.api_core.exceptions import NotFound

        client = self._client()
        try:
            meta = client.get_table(f"{client.project}.{self.config['dataset']}.{table}")
        except NotFound as exc:
            raise KeyError(table) from exc
        return [(f.name, f.field_type) for f in meta.schema]
