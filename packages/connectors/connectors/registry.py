"""Maps a configured data source's ``kind`` to its adapter class.

Concrete adapters are registered here as they land (Phase 1). Looking one up
before it's implemented raises ``NotImplementedError`` rather than failing silently.
"""

from __future__ import annotations

from typing import Any

from connectors.base import DataSourceAdapter
from connectors.types import DataSourceKind

_REGISTRY: dict[DataSourceKind, type[DataSourceAdapter]] = {}


def register(kind: DataSourceKind, adapter_cls: type[DataSourceAdapter]) -> None:
    _REGISTRY[kind] = adapter_cls


def create_adapter(kind: DataSourceKind, config: dict[str, Any]) -> DataSourceAdapter:
    try:
        adapter_cls = _REGISTRY[kind]
    except KeyError as exc:
        raise NotImplementedError(
            f"no adapter registered for {kind!r} yet — BigQuery/PostgreSQL adapters ship in Phase 1"
        ) from exc
    return adapter_cls(config)
