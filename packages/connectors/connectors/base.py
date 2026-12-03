"""Adapter interface every warehouse connector implements.

Phase 0 ships the interface and the shared SQL guard only. The BigQuery and
PostgreSQL implementations (``connectors.bigquery.BigQueryAdapter`` /
``connectors.postgres.PostgresAdapter``) land in Phase 1, selected via
:data:`connectors.types.DataSourceKind`.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from connectors.types import QueryResult


class DataSourceAdapter(ABC):
    """Read-only access to one configured StriimWatcher monitoring warehouse."""

    def __init__(self, config: dict[str, Any]) -> None:
        self.config = config

    @abstractmethod
    async def test_connection(self) -> None:
        """Raise if the configured credentials/connection are not usable."""

    @abstractmethod
    async def run_query(
        self,
        sql: str,
        *,
        row_limit: int = 10_000,
        timeout_seconds: int = 30,
        max_bytes_scanned: int | None = None,
    ) -> QueryResult:
        """Execute a guarded, read-only SQL statement and return its rows.

        Implementations must call :func:`validate_select_only` on ``sql`` before
        doing anything else — this base class does not call it for you, so every
        concrete adapter's ``run_query`` should start with::

            validate_select_only(sql, dialect=self.dialect)
        """

    @property
    @abstractmethod
    def dialect(self) -> str:
        """sqlglot dialect name for this adapter (``"bigquery"`` or ``"postgres"``)."""

    @abstractmethod
    async def describe_table(self, table: str) -> list[tuple[str, str]]:
        """``(column, type)`` pairs for one table, read from catalog metadata —
        never by querying the table itself, so on BigQuery it scans no bytes.
        ``table`` is a bare name (no dataset/schema); raises ``KeyError`` if it
        doesn't exist."""

    @abstractmethod
    async def list_tables(self) -> list[str]:
        """Schema introspection — used by Settings' test-connection step and by the
        Cross-Table Correlator agent to know what it may ask about."""
