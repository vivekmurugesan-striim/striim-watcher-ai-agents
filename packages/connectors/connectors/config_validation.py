"""Validates a data source's ``config`` dict against what its ``kind`` actually
needs, independent of any API framework — so the same checks apply whether the
caller is the REST API, a future CLI, or a test.

Raising early and clearly here matters in practice: BigQuery's own error for a
malformed project ID (``Invalid resource name projects/X; Project id: X``) is
a real message a real user hit, from pasting a GCP *project name* (mixed case,
spaces allowed) into the *project ID* field (lowercase/digits/hyphens only,
and a completely different value from the name in most projects). Catching
that before it reaches Google turns a cryptic 400 into an actionable message.
"""

from __future__ import annotations

import re

from connectors.types import DataSourceKind

#: GCP project ID rules: 6-30 chars, lowercase letters/digits/hyphens, must
#: start with a letter, may not end with a hyphen.
_PROJECT_ID_PATTERN = re.compile(r"^[a-z][a-z0-9-]{4,28}[a-z0-9]$")


class InvalidDataSourceConfigError(ValueError):
    """Raised when a data source's config doesn't match what its kind needs."""


def _require_str(config: dict, key: str) -> str:
    value = config.get(key)
    if not isinstance(value, str) or not value.strip():
        raise InvalidDataSourceConfigError(f"'{key}' is required")
    return value


def _validate_bigquery_config(config: dict) -> None:
    project_id = _require_str(config, "project_id")
    _require_str(config, "dataset")

    if not _PROJECT_ID_PATTERN.fullmatch(project_id):
        hint = (
            " That looks like a project *name* rather than a project *ID* — "
            "GCP project IDs are lowercase letters, digits and hyphens only. "
            "Find the real one in IAM & Admin → Settings."
            if project_id != project_id.lower()
            else ""
        )
        raise InvalidDataSourceConfigError(
            f"'{project_id}' isn't a valid GCP project ID (6-30 lowercase letters, "
            f"digits or hyphens, starting with a letter).{hint}"
        )


def _validate_postgres_config(config: dict) -> None:
    _require_str(config, "host")
    _require_str(config, "database")
    _require_str(config, "user")
    _require_str(config, "schema")

    port = config.get("port")
    if not isinstance(port, int) or isinstance(port, bool) or not (1 <= port <= 65535):
        raise InvalidDataSourceConfigError("'port' must be an integer between 1 and 65535")


_VALIDATORS = {
    DataSourceKind.BIGQUERY: _validate_bigquery_config,
    DataSourceKind.POSTGRES: _validate_postgres_config,
}


def validate_data_source_config(kind: DataSourceKind, config: dict) -> None:
    """Raises :class:`InvalidDataSourceConfigError` if ``config`` is missing or
    malformed for the given ``kind``. A no-op on success."""
    _VALIDATORS[kind](config)
