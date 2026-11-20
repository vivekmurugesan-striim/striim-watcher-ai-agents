"""Registers the built-in adapters. Call once at process startup (the API's
lifespan handler does this) rather than at import time, so importing
``connectors`` alone never pulls in the BigQuery/PostgreSQL client libraries
unless something actually asks for them.
"""

from __future__ import annotations

from connectors.registry import register
from connectors.types import DataSourceKind


def register_builtin_adapters() -> None:
    from connectors.bigquery import BigQueryAdapter
    from connectors.postgres import PostgresAdapter

    register(DataSourceKind.BIGQUERY, BigQueryAdapter)
    register(DataSourceKind.POSTGRES, PostgresAdapter)
