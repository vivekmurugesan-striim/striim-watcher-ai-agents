from __future__ import annotations

import re
from datetime import timedelta
from typing import Any

from appdb import get_db
from connectors.base import DataSourceAdapter
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sw_agents.deterministic import available_tables, latest_batchdate
from sw_agents.parsing import sql_timestamp, to_float

from app.schemas.warehouse import (
    LatencyPoint,
    LatencySeries,
    LatencyTrend,
    LatencyTrendPoint,
    PipelineApp,
    PipelineHistory,
    PipelinePath,
    PipelinesResponse,
    ThroughputPoint,
)
from app.warehouse import build_adapter, cached, default_data_source

router = APIRouter(prefix="/pipelines", tags=["pipelines"])

#: The adapters take no bound parameters, and PostgreSQL and BigQuery escape
#: quotes differently, so an app name is only ever interpolated after passing
#: this (no quotes, backslashes or whitespace) *and* matching an app in
#: StriimWatcher's latest snapshot.
_APP_NAME_PATTERN = re.compile(r"^[A-Za-z0-9_.$:\-]{1,200}$")


def _lee_minutes(value: Any) -> float | None:
    ms = to_float(value)
    return round(ms / 60_000, 2) if ms is not None else None


async def _snapshot(adapter: DataSourceAdapter) -> PipelinesResponse:
    present = await available_tables(adapter)
    unavailable = [t for t in ("striim_mon_appdetail", "striim_mon_lee") if t not in present]

    apps: dict[str, PipelineApp] = {}
    as_of = None
    if "striim_mon_appdetail" in present:
        as_of = await latest_batchdate(adapter, "striim_mon_appdetail")
        if as_of is not None:
            result = await adapter.run_query(
                "SELECT appName AS app_name, appStatus AS status, isBackpressured AS is_backpressured, "
                "totalInput AS total_input, totalOutput AS total_output, deploymentOn AS deployment_on, "
                "latestActivity AS latest_activity "
                f"FROM striim_mon_appdetail WHERE batchdate >= '{sql_timestamp(as_of)}'"
            )
            for row in result.rows:
                if row.get("app_name") is None:
                    continue
                apps[row["app_name"]] = PipelineApp(
                    app_name=row["app_name"],
                    status=row.get("status"),
                    is_backpressured=row.get("is_backpressured"),
                    total_input=to_float(row.get("total_input")),
                    total_output=to_float(row.get("total_output")),
                    deployment_on=row.get("deployment_on"),
                    latest_activity=row.get("latest_activity"),
                    paths=[],
                )

    if "striim_mon_lee" in present:
        latest_lee = await latest_batchdate(adapter, "striim_mon_lee")
        if latest_lee is not None:
            result = await adapter.run_query(
                "SELECT sourceApp AS source_app, sourceName AS source_name, sourceType AS source_type, "
                "targetApp AS target_app, targetName AS target_name, targetType AS target_type, "
                "avgLEE AS avg_lee "
                f"FROM striim_mon_lee WHERE batchdate >= '{sql_timestamp(latest_lee)}'"
            )
            for row in result.rows:
                app_name = row.get("source_app")
                if app_name is None:
                    continue
                if app_name not in apps:
                    apps[app_name] = PipelineApp(
                        app_name=app_name,
                        status=None,
                        is_backpressured=None,
                        total_input=None,
                        total_output=None,
                        deployment_on=None,
                        latest_activity=None,
                        paths=[],
                    )
                apps[app_name].paths.append(
                    PipelinePath(
                        source_name=row.get("source_name"),
                        source_type=row.get("source_type"),
                        target_app=row.get("target_app"),
                        target_name=row.get("target_name"),
                        target_type=row.get("target_type"),
                        avg_lee_minutes=_lee_minutes(row.get("avg_lee")),
                    )
                )

    return PipelinesResponse(
        as_of=as_of,
        unavailable_tables=unavailable,
        applications=sorted(apps.values(), key=lambda a: a.app_name),
    )


@router.get("", response_model=PipelinesResponse)
async def list_pipelines(db: AsyncSession = Depends(get_db)) -> PipelinesResponse:
    """Every application in StriimWatcher's latest poll, with its source → target
    paths and their current end-to-end latency."""
    data_source = await default_data_source(db)
    adapter = build_adapter(data_source)
    return await cached(data_source, ("pipelines",), lambda: _snapshot(adapter))


@router.get("/latency-trend", response_model=LatencyTrend)
async def latency_trend(
    hours: int = Query(default=24, ge=1, le=168), db: AsyncSession = Depends(get_db)
) -> LatencyTrend:
    """Average and worst end-to-end latency across every source → target path,
    per StriimWatcher poll, over the last ``hours``."""
    data_source = await default_data_source(db)
    adapter = build_adapter(data_source)

    async def produce() -> LatencyTrend:
        if "striim_mon_lee" not in await available_tables(adapter):
            return LatencyTrend(hours=hours, unavailable_tables=["striim_mon_lee"], points=[])
        latest = await latest_batchdate(adapter, "striim_mon_lee")
        if latest is None:
            return LatencyTrend(hours=hours, unavailable_tables=[], points=[])
        result = await adapter.run_query(
            "SELECT batchdate AS batchdate, AVG(avgLEE) AS avg_lee, MAX(avgLEE) AS max_lee, "
            "COUNT(*) AS paths FROM striim_mon_lee "
            f"WHERE batchdate >= '{sql_timestamp(latest - timedelta(hours=hours))}' "
            "GROUP BY batchdate ORDER BY batchdate"
        )
        return LatencyTrend(
            hours=hours,
            unavailable_tables=[],
            points=[
                LatencyTrendPoint(
                    batchdate=r["batchdate"],
                    avg_lee_minutes=_lee_minutes(r.get("avg_lee")),
                    max_lee_minutes=_lee_minutes(r.get("max_lee")),
                    paths=int(r.get("paths") or 0),
                )
                for r in result.rows
            ],
        )

    return await cached(data_source, ("latency-trend", hours), produce)


@router.get("/{app_name}/history", response_model=PipelineHistory)
async def pipeline_history(
    app_name: str, hours: int = Query(default=24, ge=1, le=168), db: AsyncSession = Depends(get_db)
) -> PipelineHistory:
    if not _APP_NAME_PATTERN.match(app_name):
        raise HTTPException(status_code=400, detail="invalid application name")
    data_source = await default_data_source(db)
    adapter = build_adapter(data_source)
    snapshot = await cached(data_source, ("pipelines",), lambda: _snapshot(adapter))
    if app_name not in {a.app_name for a in snapshot.applications}:
        raise HTTPException(status_code=404, detail=f"application {app_name!r} not in StriimWatcher's latest poll")

    async def produce() -> PipelineHistory:
        present = await available_tables(adapter)
        throughput: list[ThroughputPoint] = []
        latency: dict[tuple[Any, Any], LatencySeries] = {}

        if "striim_mon_appdetail" in present and snapshot.as_of is not None:
            cutoff = sql_timestamp(snapshot.as_of - timedelta(hours=hours))
            result = await adapter.run_query(
                "SELECT batchdate AS batchdate, appStatus AS status, isBackpressured AS is_backpressured, "
                "totalInput AS total_input, totalOutput AS total_output "
                f"FROM striim_mon_appdetail WHERE appName = '{app_name}' AND batchdate >= '{cutoff}' "
                "ORDER BY batchdate"
            )
            throughput = [
                ThroughputPoint(
                    batchdate=r["batchdate"],
                    status=r.get("status"),
                    is_backpressured=r.get("is_backpressured"),
                    total_input=to_float(r.get("total_input")),
                    total_output=to_float(r.get("total_output")),
                )
                for r in result.rows
            ]

        if "striim_mon_lee" in present:
            latest_lee = await latest_batchdate(adapter, "striim_mon_lee")
            if latest_lee is not None:
                cutoff = sql_timestamp(latest_lee - timedelta(hours=hours))
                result = await adapter.run_query(
                    "SELECT batchdate AS batchdate, sourceName AS source_name, targetName AS target_name, "
                    "avgLEE AS avg_lee "
                    f"FROM striim_mon_lee WHERE sourceApp = '{app_name}' AND batchdate >= '{cutoff}' "
                    "ORDER BY batchdate"
                )
                for r in result.rows:
                    key = (r.get("source_name"), r.get("target_name"))
                    series = latency.setdefault(
                        key, LatencySeries(source_name=key[0], target_name=key[1], points=[])
                    )
                    series.points.append(
                        LatencyPoint(batchdate=r["batchdate"], avg_lee_minutes=_lee_minutes(r.get("avg_lee")))
                    )

        return PipelineHistory(app_name=app_name, hours=hours, throughput=throughput, latency=list(latency.values()))

    return await cached(data_source, ("pipeline-history", app_name, hours), produce)
