"""Watches per-node CPU, free memory, and Striim version from
``striim_mon_node_cluster`` — the cluster-hardware table StriimWatcher
populates when ``Include Node Cluster`` is on.

Deliberately scoped to ``striim_mon_node_cluster`` alone for this first pass.
``striim_mon_system_configuration``'s DISK_SPACE/MEMORY rows and
``striim_mon_node_applications``'s per-app CPU are real, documented tables,
but StriimWatcher's own data dictionary doesn't pin down their value formats
precisely enough to parse with confidence — a follow-up, not a guess.

CPU is reported per-core, not as a percentage of total machine capacity (an
8-core node can legitimately show 800%) — StriimWatcher's own FAQ makes the
same point. The default thresholds below assume a roughly 8-core node;
``cpu_warning_pct``/``cpu_critical_pct`` in ``ctx.params`` should be tuned to
each deployment's actual core count rather than trusted as a universal cutoff.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from statistics import mean
from typing import Any

from sw_agents.base import AgentContext, BaseAgent, Finding, Severity
from sw_agents.deterministic import Detection, summarize_detections

_MEMORY_PATTERN = re.compile(r"([\d.]+)\s*([a-zA-Z]+)")
_MEMORY_UNITS = {"b": 1, "kb": 1024, "mb": 1024**2, "gb": 1024**3, "tb": 1024**4}


def _parse_memory_bytes(raw: str | None) -> float | None:
    """Parses a freemem value like ``"2.1 GB"`` into bytes. Returns ``None``
    for anything that doesn't match a recognized unit — StriimWatcher
    documents this field only as "free memory (raw string with units)", so a
    value in a format we don't recognize is dropped rather than guessed at."""
    if not raw:
        return None
    match = _MEMORY_PATTERN.match(raw.strip())
    if not match:
        return None
    value, unit = match.groups()
    multiplier = _MEMORY_UNITS.get(unit.lower())
    if multiplier is None:
        return None
    try:
        return float(value) * multiplier
    except ValueError:
        return None


def _format_bytes(num_bytes: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if abs(num_bytes) < 1024:
            return f"{num_bytes:.1f} {unit}"
        num_bytes /= 1024
    return f"{num_bytes:.1f} TB"


class ResourceHealthAgent(BaseAgent):
    key = "resource-health"
    name = "Resource Health Agent"
    category = "infrastructure"
    default_schedule_cron = "*/15 * * * *"

    async def run(self, ctx: AgentContext) -> list[Finding]:
        params = ctx.params
        lookback_minutes = params.get("lookback_minutes", 120)
        cpu_warning_pct = params.get("cpu_warning_pct", 600.0)
        cpu_critical_pct = params.get("cpu_critical_pct", 800.0)
        freemem_warning_bytes = params.get("freemem_warning_bytes", 1 * 1024**3)
        freemem_critical_bytes = params.get("freemem_critical_bytes", 256 * 1024**2)

        cutoff = (datetime.now(UTC) - timedelta(minutes=lookback_minutes)).isoformat()
        result = await ctx.data_source.run_query(
            "SELECT nodename, striimversion, freemem, cpurate, batchdate "
            "FROM striim_mon_node_cluster "
            f"WHERE batchdate >= '{cutoff}' "
            "ORDER BY nodename, batchdate"
        )

        by_node: dict[str, list[dict[str, Any]]] = {}
        for row in result.rows:
            by_node.setdefault(row["nodename"], []).append(row)

        detections: list[Detection] = []
        versions_seen: dict[str, set[str]] = {}

        for nodename, rows in by_node.items():
            detections.extend(
                self._cpu_detections(nodename, rows, lookback_minutes, cpu_warning_pct, cpu_critical_pct)
            )
            detections.extend(
                self._memory_detections(
                    nodename, rows, lookback_minutes, freemem_warning_bytes, freemem_critical_bytes
                )
            )
            latest_version = rows[-1].get("striimversion")
            if latest_version:
                versions_seen.setdefault(latest_version, set()).add(nodename)

        if len(versions_seen) > 1:
            detections.append(self._version_skew_detection(versions_seen))

        return await summarize_detections(ctx.model_router, detections)

    @staticmethod
    def _cpu_detections(
        nodename: str,
        rows: list[dict[str, Any]],
        lookback_minutes: int,
        warning_pct: float,
        critical_pct: float,
    ) -> list[Detection]:
        cpu_values = [r["cpurate"] for r in rows if r.get("cpurate") is not None]
        if not cpu_values:
            return []
        avg_cpu = mean(cpu_values)
        if avg_cpu >= critical_pct:
            severity, threshold = Severity.CRITICAL, critical_pct
        elif avg_cpu >= warning_pct:
            severity, threshold = Severity.WARNING, warning_pct
        else:
            return []
        return [
            Detection(
                severity=severity,
                entity_type="node",
                entity_name=nodename,
                title=f"{nodename}: sustained high CPU",
                raw_description=(
                    f"Node {nodename} averaged {avg_cpu:.0f}% CPU (per-core) over the last "
                    f"{lookback_minutes} minutes across {len(cpu_values)} samples, at or above the "
                    f"{threshold:.0f}% threshold."
                ),
                evidence={
                    "avg_cpurate": avg_cpu,
                    "sample_count": len(cpu_values),
                    "lookback_minutes": lookback_minutes,
                },
            )
        ]

    @staticmethod
    def _memory_detections(
        nodename: str,
        rows: list[dict[str, Any]],
        lookback_minutes: int,
        warning_bytes: float,
        critical_bytes: float,
    ) -> list[Detection]:
        raw_series = [_parse_memory_bytes(r.get("freemem")) for r in rows]
        series: list[float] = [v for v in raw_series if v is not None]
        if not series:
            return []
        latest_mem, oldest_mem = series[-1], series[0]
        declining = latest_mem < oldest_mem
        evidence = {
            "latest_freemem_bytes": latest_mem,
            "oldest_freemem_bytes": oldest_mem,
            "declining": declining,
            "lookback_minutes": lookback_minutes,
        }
        if latest_mem <= critical_bytes:
            return [
                Detection(
                    severity=Severity.CRITICAL,
                    entity_type="node",
                    entity_name=nodename,
                    title=f"{nodename}: critical free memory",
                    raw_description=(
                        f"Node {nodename} has {_format_bytes(latest_mem)} free memory, at or below the "
                        f"{_format_bytes(critical_bytes)} critical threshold"
                        + (
                            f", down from {_format_bytes(oldest_mem)} over the last {lookback_minutes} minutes"
                            if declining
                            else ""
                        )
                        + "."
                    ),
                    evidence=evidence,
                )
            ]
        if latest_mem <= warning_bytes and declining:
            return [
                Detection(
                    severity=Severity.WARNING,
                    entity_type="node",
                    entity_name=nodename,
                    title=f"{nodename}: free memory declining",
                    raw_description=(
                        f"Node {nodename} free memory fell from {_format_bytes(oldest_mem)} to "
                        f"{_format_bytes(latest_mem)} over the last {lookback_minutes} minutes, now at or "
                        f"below the {_format_bytes(warning_bytes)} warning threshold."
                    ),
                    evidence=evidence,
                )
            ]
        return []

    @staticmethod
    def _version_skew_detection(versions_seen: dict[str, set[str]]) -> Detection:
        parts = ", ".join(f"{v} ({', '.join(sorted(nodes))})" for v, nodes in sorted(versions_seen.items()))
        return Detection(
            severity=Severity.INFO,
            entity_type="cluster",
            entity_name="version-skew",
            title="Nodes running different Striim versions",
            raw_description=f"This cluster's nodes are running different Striim versions: {parts}.",
            evidence={"versions": {v: sorted(nodes) for v, nodes in versions_seen.items()}},
        )
