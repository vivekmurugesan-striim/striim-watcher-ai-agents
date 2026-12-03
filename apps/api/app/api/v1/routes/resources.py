from __future__ import annotations

import json
from datetime import timedelta

from appdb import get_db
from connectors.base import DataSourceAdapter
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sw_agents.deterministic import available_tables, latest_batchdate
from sw_agents.parsing import parse_bytes, sql_timestamp, to_float

from app.schemas.warehouse import DiskUsage, MemoryMetric, NodePoint, NodesResponse, NodeSummary
from app.warehouse import build_adapter, cached, default_data_source

router = APIRouter(prefix="/resources", tags=["resources"])

_NODES = "striim_mon_node_cluster"
_SYSTEM = "striim_mon_system_configuration"


def _cpu(value: object) -> float | None:
    return to_float(str(value).rstrip("%")) if value is not None else None


async def _nodes(adapter: DataSourceAdapter, hours: int) -> NodesResponse:
    present = await available_tables(adapter)
    unavailable = [t for t in (_NODES, _SYSTEM) if t not in present]

    nodes: dict[str, NodeSummary] = {}
    as_of = None
    if _NODES in present:
        as_of = await latest_batchdate(adapter, _NODES)
        if as_of is not None:
            result = await adapter.run_query(
                "SELECT batchdate AS batchdate, nodename AS node_name, cpurate AS cpu, freemem AS free_mem, "
                "striimversion AS version, uptime AS uptime "
                f"FROM {_NODES} WHERE batchdate >= '{sql_timestamp(as_of - timedelta(hours=hours))}' "
                "ORDER BY batchdate"
            )
            for row in result.rows:
                name = row.get("node_name")
                if name is None:
                    continue
                cpu, free = _cpu(row.get("cpu")), parse_bytes(row.get("free_mem"))
                node = nodes.setdefault(
                    name,
                    NodeSummary(node_name=name, striim_version=None, uptime=None, cpu_percent=None,
                                free_mem_bytes=None, points=[]),
                )
                node.points.append(NodePoint(batchdate=row["batchdate"], cpu_percent=cpu, free_mem_bytes=free))
                # Rows are oldest first, so the last one seen is the latest poll.
                node.cpu_percent, node.free_mem_bytes = cpu, free
                node.striim_version = row.get("version") or node.striim_version
                node.uptime = row.get("uptime") or node.uptime

    memory: list[MemoryMetric] = []
    disks: list[DiskUsage] = []
    if _SYSTEM in present:
        latest = await latest_batchdate(adapter, _SYSTEM)
        if latest is not None:
            result = await adapter.run_query(
                "SELECT configType AS config_type, parameterName AS name, parameterValue AS value "
                f"FROM {_SYSTEM} WHERE batchdate >= '{sql_timestamp(latest)}' "
                "AND configType IN ('MEMORY', 'DISK_SPACE')"
            )
            for row in result.rows:
                name = row.get("name")
                if not name:
                    continue
                if row.get("config_type") == "MEMORY":
                    memory.append(MemoryMetric(name=name, value_bytes=to_float(row.get("value"))))
                    continue
                try:
                    detail = json.loads(row.get("value") or "")
                except (TypeError, ValueError):
                    continue
                if isinstance(detail, dict):
                    disks.append(
                        DiskUsage(
                            mount=name,
                            used_bytes=to_float(detail.get("used_bytes")),
                            total_bytes=to_float(detail.get("total_bytes")),
                            usable_bytes=to_float(detail.get("usable_bytes")),
                        )
                    )
    memory.sort(key=lambda m: m.name)
    disks.sort(key=lambda d: d.mount)
    return NodesResponse(
        as_of=as_of, hours=hours, unavailable_tables=unavailable,
        nodes=sorted(nodes.values(), key=lambda n: n.node_name), memory=memory, disks=disks,
    )


@router.get("/nodes", response_model=NodesResponse)
async def list_nodes(
    hours: int = Query(default=24, ge=1, le=168), db: AsyncSession = Depends(get_db)
) -> NodesResponse:
    """Each Striim node's CPU and free memory over the last ``hours``, plus
    the cluster's latest JVM memory and disk figures."""
    data_source = await default_data_source(db)
    adapter = build_adapter(data_source)
    return await cached(data_source, ("nodes", hours), lambda: _nodes(adapter, hours))
