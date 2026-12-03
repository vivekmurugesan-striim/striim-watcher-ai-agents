from __future__ import annotations

from datetime import timedelta
from typing import Any

from appdb import get_db
from connectors.base import DataSourceAdapter
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sw_agents.deterministic import available_tables, latest_batchdate
from sw_agents.parsing import sql_timestamp, to_float

from app.schemas.warehouse import ConnectorComponent, ConnectorTypeUsage, ConnectorUsageResponse
from app.warehouse import build_adapter, cached, default_data_source

router = APIRouter(prefix="/connectors", tags=["connectors"])

_TABLES = ("striim_mon_lee", "striim_mon_source_information", "striim_mon_target_information")


async def _usage(adapter: DataSourceAdapter, hours: int) -> ConnectorUsageResponse:
    present = await available_tables(adapter)
    unavailable = [t for t in _TABLES if t not in present]

    # Adapter types only live in striim_mon_lee, so it's both the usage-share
    # source and how components from the other two tables get a type.
    component_types: dict[tuple[str, Any, Any], str] = {}
    usage: dict[tuple[str, str], tuple[set[Any], set[Any]]] = {}
    as_of = None
    if "striim_mon_lee" in present:
        as_of = await latest_batchdate(adapter, "striim_mon_lee")
        if as_of is not None:
            result = await adapter.run_query(
                "SELECT DISTINCT sourceApp AS source_app, sourceName AS source_name, sourceType AS source_type, "
                "targetApp AS target_app, targetName AS target_name, targetType AS target_type "
                "FROM striim_mon_lee "
                f"WHERE batchdate >= '{sql_timestamp(as_of - timedelta(hours=hours))}'"
            )
            for row in result.rows:
                for role, app, name, kind in (
                    ("source", row["source_app"], row["source_name"], row["source_type"]),
                    ("target", row["target_app"], row["target_name"], row["target_type"]),
                ):
                    if not kind or app is None or name is None:
                        continue
                    component_types[(role, app, name)] = kind
                    typed_components, typed_apps = usage.setdefault((kind, role), (set(), set()))
                    typed_components.add((app, name))
                    typed_apps.add(app)

    components: list[ConnectorComponent] = []
    if "striim_mon_source_information" in present:
        latest = await latest_batchdate(adapter, "striim_mon_source_information")
        if latest is not None:
            result = await adapter.run_query(
                "SELECT appName AS app_name, componentName AS component_name, sourceRate AS event_rate, "
                "cpuRate AS cpu_rate, readLag AS read_lag, sourceFreshnessMinutes AS freshness "
                f"FROM striim_mon_source_information WHERE batchdate >= '{sql_timestamp(latest)}'"
            )
            for row in result.rows:
                if row.get("app_name") is None or row.get("component_name") is None:
                    continue
                lag_ms = to_float(row.get("read_lag"))
                components.append(
                    ConnectorComponent(
                        app_name=row["app_name"],
                        component_name=row["component_name"],
                        role="source",
                        connector_type=component_types.get(("source", row["app_name"], row["component_name"])),
                        event_rate=to_float(row.get("event_rate")),
                        cpu_rate=to_float(row.get("cpu_rate")),
                        read_lag_minutes=round(lag_ms / 60_000, 2) if lag_ms is not None else None,
                        source_freshness_minutes=to_float(row.get("freshness")),
                    )
                )
    if "striim_mon_target_information" in present:
        latest = await latest_batchdate(adapter, "striim_mon_target_information")
        if latest is not None:
            result = await adapter.run_query(
                "SELECT appName AS app_name, componentName AS component_name, targetRate AS event_rate, "
                "cpuRate AS cpu_rate, discardedEventCount AS discarded "
                f"FROM striim_mon_target_information WHERE batchdate >= '{sql_timestamp(latest)}'"
            )
            for row in result.rows:
                if row.get("app_name") is None or row.get("component_name") is None:
                    continue
                components.append(
                    ConnectorComponent(
                        app_name=row["app_name"],
                        component_name=row["component_name"],
                        role="target",
                        connector_type=component_types.get(("target", row["app_name"], row["component_name"])),
                        event_rate=to_float(row.get("event_rate")),
                        cpu_rate=to_float(row.get("cpu_rate")),
                        discarded_events=to_float(row.get("discarded")),
                    )
                )

    types = [
        ConnectorTypeUsage(connector_type=kind, role=role, component_count=len(comps), app_count=len(apps))
        for (kind, role), (comps, apps) in usage.items()
    ]
    types.sort(key=lambda t: (-t.component_count, t.connector_type))
    components.sort(key=lambda c: (c.role, c.app_name, c.component_name))
    return ConnectorUsageResponse(
        as_of=as_of, hours=hours, unavailable_tables=unavailable, types=types, components=components
    )


@router.get("/usage", response_model=ConnectorUsageResponse)
async def connector_usage(
    hours: int = Query(default=24, ge=1, le=168), db: AsyncSession = Depends(get_db)
) -> ConnectorUsageResponse:
    """Connector-type usage share (from the source/target types in
    striim_mon_lee over the last ``hours``) plus each source and target
    component's latest throughput, CPU, and health metrics."""
    data_source = await default_data_source(db)
    adapter = build_adapter(data_source)
    return await cached(data_source, ("connector-usage", hours), lambda: _usage(adapter, hours))
