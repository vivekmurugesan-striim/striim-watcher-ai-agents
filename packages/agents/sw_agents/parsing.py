"""Value coercion shared by the built-in agents.

StriimWatcher stores several numeric metrics as TEXT (OJet memory figures,
Oracle transaction op counts, free memory), and the two warehouses hand back
numbers and timestamps in different Python types (``Decimal`` and naive
``datetime`` from PostgreSQL, ``float`` and tz-aware ``datetime`` from
BigQuery). Everything here normalizes those, and returns ``None`` rather than
guessing when a value doesn't parse.
"""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, time
from decimal import Decimal
from typing import Any

_QUANTITY_PATTERN = re.compile(r"^\s*(-?[\d.]+)\s*([a-zA-Z]*)\s*$")
_BYTE_UNITS = {"b": 1, "kb": 1024, "mb": 1024**2, "gb": 1024**3, "tb": 1024**4}


def to_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float, Decimal)):
        return float(value)
    try:
        return float(str(value).strip())
    except ValueError:
        return None


def parse_bytes(raw: Any) -> float | None:
    """Parses a value like ``"2.1 GB"`` into bytes. A value in a unit we
    don't recognize is dropped rather than guessed at."""
    if raw is None:
        return None
    match = _QUANTITY_PATTERN.match(str(raw))
    if not match:
        return None
    value, unit = match.groups()
    multiplier = _BYTE_UNITS.get(unit.lower()) if unit else None
    if multiplier is None:
        return None
    try:
        return float(value) * multiplier
    except ValueError:
        return None


def parse_quantity(raw: Any) -> tuple[float, str] | None:
    """Parses ``"512"``, ``"512 MB"`` or ``512.0`` into ``(value, unit_family)``,
    normalizing byte units to bytes. ``unit_family`` is ``"bytes"`` or ``""``
    (unitless), so callers can refuse to compare a sized value with a bare
    number."""
    as_number = to_float(raw)
    if as_number is not None:
        return as_number, ""
    as_bytes = parse_bytes(raw)
    if as_bytes is not None:
        return as_bytes, "bytes"
    return None


def as_utc(value: Any) -> datetime | None:
    """PostgreSQL ``TIMESTAMP`` columns come back naive; StriimWatcher writes
    them in UTC, so a naive value is treated as UTC."""
    if not isinstance(value, datetime):
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def sql_timestamp(value: datetime) -> str:
    """A timestamp literal both PostgreSQL (``TIMESTAMP``) and BigQuery
    (``TIMESTAMP``, read as UTC) accept in a comparison."""
    utc = as_utc(value)
    assert utc is not None
    return utc.strftime("%Y-%m-%d %H:%M:%S.%f")


def jsonable(value: Any) -> Any:
    """Finding evidence is stored as JSON; warehouse values (``Decimal``, dates, ...) often aren't."""
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, datetime):
        utc = as_utc(value)
        return utc.isoformat() if utc else None
    if isinstance(value, (date, time)):  # BigQuery DATE / TIME columns
        return value.isoformat()
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    if isinstance(value, dict):
        return {str(k): jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonable(v) for v in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)  # anything else a driver hands back (UUID, Interval, ...)
