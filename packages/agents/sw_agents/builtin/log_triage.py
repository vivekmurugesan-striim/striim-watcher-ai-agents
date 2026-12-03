"""Log & Alert Triage Agent — clusters ``striim_mon_log_watcher`` (Striim
ERROR/WARN lines and StriimWatcher Smart Alerts) into one finding per
repeated or never-before-seen signature, and has a model triage each new
cluster: how serious it is, what it likely means, and which open findings
from other agents it relates to (it can query the warehouse to check).

What counts as a cluster, and whether it's new, is decided deterministically
(``sw_agents.logsig``) — the model only explains and ranks. A cluster that
was already triaged and is still open keeps its earlier explanation, so a
burst that lasts hours costs one model call, not one every five minutes.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sw_agents.agentic import (
    WAREHOUSE_PRIMER,
    TerminalTool,
    WarehouseTools,
    data_block,
    format_open_findings,
    run_tool_loop,
)
from sw_agents.base import (
    AgentContext,
    BaseAgent,
    Finding,
    FindingKind,
    OpenFinding,
    ParamDoc,
    Severity,
)
from sw_agents.deterministic import NoApplicableChecksError, available_tables, latest_batchdate
from sw_agents.logsig import Signature, entity_for, signature, title_for
from sw_agents.parsing import as_utc, jsonable, sql_timestamp

logger = logging.getLogger(__name__)

TABLE = "striim_mon_log_watcher"
_IGNORED_LEVELS = {"INFO", "DEBUG", "TRACE"}
_SEVERITIES = {s.value for s in Severity}


@dataclass
class Cluster:
    id: str
    sig: Signature
    entity_type: str
    entity_name: str
    count: int = 0
    first_log: datetime | None = None
    last_log: datetime | None = None
    servers: set[str] = field(default_factory=set)
    sample_message: str = ""
    sample_context: str = ""
    is_new: bool = False

    @property
    def title(self) -> str:
        return title_for(self.sig, self.entity_name)

    def describe(self) -> str:
        return (
            f"{self.id}: {self.entity_type} {self.entity_name} — {self.sig.family} '{self.sig.label}', "
            f"{self.count} occurrence(s) between {_fmt(self.first_log)} and {_fmt(self.last_log)} UTC "
            f"on {', '.join(sorted(self.servers)) or 'unknown server'}; "
            f"{'NEW: not seen in the baseline period' if self.is_new else 'seen before in the baseline period'}\n"
            f"  message: {self.sample_message[:300]}\n"
            f"  context: {self.sample_context[:800]}"
        )


def _fmt(value: datetime | None) -> str:
    return f"{value:%Y-%m-%d %H:%M}" if value else "?"


def _fallback(cluster: Cluster, burst_threshold: int) -> tuple[Severity, str, str]:
    sig = cluster.sig
    if cluster.is_new or cluster.count >= 5 * burst_threshold or sig.family.startswith("Application_"):
        severity = Severity.WARNING
    else:
        severity = Severity.INFO
    what = "Smart Alert" if sig.is_smart_alert else f"{sig.family} log entry"
    summary = (
        f"{cluster.count} {what}(s) matching '{sig.label}' for {cluster.entity_name} in the last "
        f"window{' — a signature not seen in the baseline period' if cluster.is_new else ''}."
    )
    action = f"Review the {cluster.entity_name} logs around {_fmt(cluster.last_log)} UTC."
    return severity, summary, action


class LogTriageAgent(BaseAgent):
    key = "log-triage"
    name = "Log & Alert Triage Agent"
    category = "log-intelligence"
    default_schedule_cron = "*/5 * * * *"

    description = (
        "Groups Striim ERROR/WARN log lines and StriimWatcher Smart Alerts into recurring "
        "signatures, flags bursts and never-before-seen errors, and has the model explain each one."
    )
    how_it_works = (
        ("Reads the last window_minutes of striim_mon_log_watcher (INFO, DEBUG and TRACE are "
        "ignored)."),
        ("Groups lines by a signature: the Java logger and method, or the Smart Alert type, with "
        "ids, numbers and addresses masked out."),
        ("Compares each signature with the previous baseline_days. A group becomes a finding when "
        "it occurs burst_threshold or more times in the window, or when its signature has never "
        "been seen before."),
        ("The model triages new groups — severity, what it means, related open findings — and may "
        "run a few read-only queries to check. Groups it already explained keep that explanation, "
        "so a long burst costs one model call, not one every run."),
        "Quiet windows make no model call at all.",
    )
    reads_tables = ("striim_mon_log_watcher", "any striim_mon_* table the model chooses to query")
    ai_usage = (
        "Deciding what is a cluster and whether it is new is deterministic; the model only ranks "
        "and explains, using read-only SQL through the guard. If the call fails, findings are "
        "still filed with factual text and retried on the next run."
    )
    parameters = (
        ParamDoc("window_minutes", 30, "Log window each run examines (StriimWatcher polls about every 15 min)."),
        ParamDoc("baseline_days", 30, "History used to decide whether a signature is new."),
        ParamDoc("burst_threshold", 10, "Occurrences in the window that make a known signature a finding."),
        ParamDoc("max_clusters", 8, "Most groups triaged per run (new signatures first)."),
        ParamDoc("max_queries", 6, "Most SQL queries the model may run per triage."),
        ParamDoc("max_steps", 5, "Most model turns per triage."),
    )

    async def run(self, ctx: AgentContext) -> list[Finding]:
        params = ctx.params
        # Two polls at StriimWatcher's usual 15-minute interval: one poll alone
        # can't tell a burst from a single noisy batch.
        window_minutes = int(params.get("window_minutes", 30))
        baseline_days = int(params.get("baseline_days", 30))
        burst_threshold = int(params.get("burst_threshold", 10))
        max_clusters = int(params.get("max_clusters", 8))

        if TABLE not in await available_tables(ctx.data_source):
            raise NoApplicableChecksError(
                f"{TABLE} doesn't exist in the configured schema/dataset — enable StriimWatcher's "
                "log watcher, or check the data source's schema/dataset setting"
            )
        latest = await latest_batchdate(ctx.data_source, TABLE)
        if latest is None:
            return []
        cutoff = latest - timedelta(minutes=window_minutes)

        window = await ctx.data_source.run_query(
            "SELECT appName AS app_name, server AS server, log_level AS log_level, "
            "SUBSTR(message, 1, 300) AS message, SUBSTR(contextbuffertext, 1, 1500) AS context, "
            f"log_date AS log_date FROM {TABLE} WHERE batchdate >= '{sql_timestamp(cutoff)}'",
            row_limit=5000,
        )
        clusters = self._cluster(window.rows)
        if not clusters:
            return []

        baseline = await ctx.data_source.run_query(
            "SELECT log_level AS log_level, SUBSTR(message, 1, 300) AS message, COUNT(*) AS n "
            f"FROM {TABLE} WHERE batchdate >= '{sql_timestamp(cutoff - timedelta(days=baseline_days))}' "
            f"AND batchdate < '{sql_timestamp(cutoff)}' GROUP BY 1, 2",
            row_limit=50_000,
        )
        # With no history at all, "new" would flag everything — novelty is unknown, not universal.
        if baseline.rows:
            seen = {signature(r.get("log_level"), r.get("message")).key for r in baseline.rows}
            for cluster in clusters:
                cluster.is_new = cluster.sig.key not in seen

        candidates = [c for c in clusters if c.is_new or c.count >= burst_threshold]
        candidates.sort(key=lambda c: (not c.is_new, -c.count))
        candidates = candidates[:max_clusters]
        for i, cluster in enumerate(candidates, start=1):
            cluster.id = f"c{i}"
        if not candidates:
            return []

        # Only clusters the model already explained keep that explanation; one
        # that got fallback text (model unavailable last time) is tried again.
        own_open = {
            f.title: f for f in ctx.open_findings
            if f.agent_key == self.key and f.evidence.get("triaged_by_model")
        }
        fresh = [c for c in candidates if c.title not in own_open]
        triage: dict[str, dict[str, Any]] = {}
        if fresh:
            try:
                triage = await self._triage(ctx, fresh)
            except Exception:
                logger.warning("log triage model call failed; using fallback text", exc_info=True)

        findings: list[Finding] = []
        for cluster in candidates:
            severity, summary, action = _fallback(cluster, burst_threshold)
            related: list[str] = []
            triaged = True
            previous = own_open.get(cluster.title)
            if cluster.id in triage:
                verdict = triage[cluster.id]
                severity = Severity(verdict["severity"])
                summary = verdict.get("summary") or summary
                action = verdict.get("recommended_action") or action
                related = [str(t) for t in verdict.get("related_findings") or []][:10]
            elif previous is not None:
                # Already triaged: keep that explanation rather than paying to re-derive it.
                severity, summary = Severity(previous.severity), previous.summary
                action = previous.recommended_action or action
                related = list(previous.evidence.get("related_findings") or [])
            else:
                triaged = False
            findings.append(
                Finding(
                    severity=severity,
                    entity_type=cluster.entity_type,
                    entity_name=cluster.entity_name,
                    title=cluster.title,
                    summary=summary,
                    recommended_action=action,
                    kind=FindingKind.ALERT,
                    evidence=jsonable(
                        {
                            "signature": cluster.sig.pattern,
                            "family": cluster.sig.family,
                            "is_smart_alert": cluster.sig.is_smart_alert,
                            "count_in_window": cluster.count,
                            "window_minutes": window_minutes,
                            "first_log": cluster.first_log,
                            "last_log": cluster.last_log,
                            "servers": sorted(cluster.servers),
                            "new_signature": cluster.is_new,
                            "baseline_days": baseline_days,
                            "sample_message": cluster.sample_message[:500],
                            "sample_context": cluster.sample_context[:1500],
                            "related_findings": related,
                            "triaged_by_model": triaged,
                            "app_name": cluster.entity_name
                            if cluster.entity_type == "application"
                            else None,
                        }
                    ),
                )
            )
        return findings

    def _cluster(self, rows: list[dict[str, Any]]) -> list[Cluster]:
        clusters: dict[tuple[str, str, str, str], Cluster] = {}
        for row in rows:
            level = (row.get("log_level") or "").strip()
            if not level or level.upper() in _IGNORED_LEVELS:
                continue
            sig = signature(level, row.get("message"))
            entity_type, entity_name = entity_for(sig, row.get("app_name"), row.get("server"))
            key = (entity_type, entity_name, *sig.key)
            cluster = clusters.get(key)
            if cluster is None:
                cluster = clusters[key] = Cluster(
                    id="", sig=sig, entity_type=entity_type, entity_name=entity_name,
                    sample_message=row.get("message") or "", sample_context=row.get("context") or "",
                )
            cluster.count += 1
            if row.get("server"):
                cluster.servers.add(str(row["server"]))
            logged = as_utc(row.get("log_date"))
            if logged is not None:
                if cluster.first_log is None or logged < cluster.first_log:
                    cluster.first_log = logged
                if cluster.last_log is None or logged > cluster.last_log:
                    cluster.last_log = logged
                    cluster.sample_message = row.get("message") or cluster.sample_message
                    cluster.sample_context = row.get("context") or cluster.sample_context
        return list(clusters.values())

    async def _triage(self, ctx: AgentContext, clusters: list[Cluster]) -> dict[str, dict[str, Any]]:
        ids = {c.id for c in clusters}
        related_pool: list[OpenFinding] = [
            f for f in ctx.open_findings
            if f.agent_key != self.key
            and (f.entity_name in {c.entity_name for c in clusters} or f.entity_type in {"application", "pipeline"})
        ]
        terminal = TerminalTool(
            name="submit_triage",
            description="Submit your triage of every log cluster. Call exactly once, at the end.",
            parameters={
                "type": "object",
                "properties": {
                    "clusters": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "cluster_id": {"type": "string"},
                                "severity": {"type": "string", "enum": sorted(_SEVERITIES)},
                                "summary": {
                                    "type": "string",
                                    "description": "1-2 plain sentences: what this means for the deployment.",
                                },
                                "recommended_action": {"type": "string"},
                                "related_findings": {
                                    "type": "array",
                                    "items": {"type": "string"},
                                    "description": "Exact titles of related open findings, if any.",
                                },
                            },
                            "required": ["cluster_id", "severity", "summary", "recommended_action"],
                        },
                    }
                },
                "required": ["clusters"],
            },
        )

        async def validate(arguments: dict[str, Any]) -> str | None:
            entries = arguments.get("clusters")
            if not isinstance(entries, list):
                return "clusters must be a list."
            seen = {e.get("cluster_id") for e in entries if isinstance(e, dict)}
            if unknown := seen - ids:
                return f"unknown cluster_id(s): {', '.join(sorted(map(str, unknown)))}."
            bad = [e.get("cluster_id") for e in entries if isinstance(e, dict) and e.get("severity") not in _SEVERITIES]
            if bad:
                return f"invalid severity for {', '.join(map(str, bad))}."
            return None

        system = (
            "You triage log activity from a Striim data-streaming deployment for an on-call operator. "
            "Each cluster groups repeated log lines or StriimWatcher Smart Alerts with one signature. "
            "Judge severity: critical = data is not flowing or will be lost; warning = degraded or "
            "likely to get worse; info = noise or benign. Prefer linking a cluster to an existing open "
            "finding over restating it. You may query the warehouse (e.g. the app's status in "
            "striim_mon_appdetail around the same time) but keep it to a few queries.\n\n"
            f"{WAREHOUSE_PRIMER}\nSQL dialect: {ctx.data_source.dialect}."
        )
        user = (
            "Triage these log clusters from the last window:\n"
            + data_block("log_clusters", "\n".join(c.describe() for c in clusters))
            + "\n\nOpen findings from the other monitoring agents:\n"
            + data_block("open_findings", format_open_findings(related_pool, limit=25))
            + "\n\nCall submit_triage with one entry per cluster."
        )
        loop = await run_tool_loop(
            ctx.model_router,
            system=system,
            user=user,
            tools=WarehouseTools(ctx.data_source, max_queries=int(ctx.params.get("max_queries", 6))),
            terminal=terminal,
            max_steps=int(ctx.params.get("max_steps", 5)),
            validate=validate,
        )
        if loop.result is None:
            return {}
        return {e["cluster_id"]: e for e in loop.result.get("clusters", []) if isinstance(e, dict)}
