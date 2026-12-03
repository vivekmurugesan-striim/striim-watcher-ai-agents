from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel


class PipelinePath(BaseModel):
    source_name: str | None
    source_type: str | None
    target_app: str | None
    target_name: str | None
    target_type: str | None
    avg_lee_minutes: float | None


class PipelineApp(BaseModel):
    app_name: str
    status: str | None
    is_backpressured: bool | None
    total_input: float | None
    total_output: float | None
    deployment_on: str | None
    latest_activity: datetime | None
    paths: list[PipelinePath]


class PipelinesResponse(BaseModel):
    as_of: datetime | None
    unavailable_tables: list[str]
    applications: list[PipelineApp]


class ThroughputPoint(BaseModel):
    batchdate: datetime
    status: str | None
    is_backpressured: bool | None
    total_input: float | None
    total_output: float | None


class LatencyPoint(BaseModel):
    batchdate: datetime
    avg_lee_minutes: float | None


class LatencySeries(BaseModel):
    source_name: str | None
    target_name: str | None
    points: list[LatencyPoint]


class PipelineHistory(BaseModel):
    app_name: str
    hours: int
    throughput: list[ThroughputPoint]
    latency: list[LatencySeries]


class ConnectorTypeUsage(BaseModel):
    connector_type: str
    role: str  # "source" | "target"
    component_count: int
    app_count: int


class ConnectorComponent(BaseModel):
    app_name: str
    component_name: str
    role: str
    connector_type: str | None
    event_rate: float | None
    cpu_rate: float | None
    read_lag_minutes: float | None = None
    source_freshness_minutes: float | None = None
    discarded_events: float | None = None


class ConnectorUsageResponse(BaseModel):
    as_of: datetime | None
    hours: int
    unavailable_tables: list[str]
    types: list[ConnectorTypeUsage]
    components: list[ConnectorComponent]


class LatencyTrendPoint(BaseModel):
    batchdate: datetime
    avg_lee_minutes: float | None
    max_lee_minutes: float | None
    paths: int


class LatencyTrend(BaseModel):
    hours: int
    unavailable_tables: list[str]
    points: list[LatencyTrendPoint]


class NodePoint(BaseModel):
    batchdate: datetime
    cpu_percent: float | None
    free_mem_bytes: float | None


class NodeSummary(BaseModel):
    node_name: str
    striim_version: str | None
    uptime: str | None
    cpu_percent: float | None
    free_mem_bytes: float | None
    points: list[NodePoint]


class MemoryMetric(BaseModel):
    name: str
    value_bytes: float | None


class DiskUsage(BaseModel):
    mount: str
    used_bytes: float | None
    total_bytes: float | None
    usable_bytes: float | None


class NodesResponse(BaseModel):
    as_of: datetime | None
    hours: int
    unavailable_tables: list[str]
    nodes: list[NodeSummary]
    #: Cluster-level JVM/physical memory and disk, from striim_mon_system_configuration
    #: (StriimWatcher doesn't record which node these belong to).
    memory: list[MemoryMetric]
    disks: list[DiskUsage]

