"""Cross-Table Correlator — the open-ended analyst. Given the other agents'
open findings, it forms hypotheses that span categories ("does node CPU
precede this app's backpressure?", "did the latency spike start when OJet
began spilling?"), tests them with guarded SQL across any ``striim_mon_*``
table, and writes up only what its queries actually support, as *insights*
with those queries attached as evidence.

Runs on two triggers: dispatched by the scheduler when other agents open new
alerts (see ``BaseAgent.trigger_on_new_findings``), looking at the recent
window around them; and a weekly sweep over the last seven days.
"""

from __future__ import annotations

from typing import Any

from sw_agents.agentic import (
    WAREHOUSE_PRIMER,
    TerminalTool,
    WarehouseTools,
    data_block,
    format_open_findings,
    run_tool_loop,
)
from sw_agents.base import AgentContext, BaseAgent, Finding, FindingKind, ParamDoc, Severity
from sw_agents.deterministic import NoApplicableChecksError, available_tables

#: Insights inform; paging-level urgency belongs to the alerts they explain.
_SEVERITIES = {Severity.INFO.value, Severity.WARNING.value}
_ENTITY_TYPES = ["application", "pipeline", "node", "source", "target", "component", "deployment"]


class CrossTableCorrelatorAgent(BaseAgent):
    key = "cross-table-correlator"
    name = "Cross-Table Correlator"
    category = "deep-analysis"
    default_schedule_cron = "0 6 * * 1"  # weekly sweep, Monday 06:00 UTC
    trigger_on_new_findings = True
    trigger_min_open_alerts = 2
    trigger_cooldown_minutes = 60

    description = (
        "An open-ended analyst: looks for relationships between other agents' alerts and across "
        "the monitoring tables, and files the ones its queries support as insights."
    )
    how_it_works = (
        ("Runs weekly (Monday 06:00 UTC) over the last sweep_lookback_hours, and also whenever "
        "another agent opens a new alert while at least 2 alerts are open (at most once an hour), "
        "looking at the last lookback_hours."),
        ("Reads the open alerts, forms hypotheses (for example: does CPU on a node precede "
        "backpressure on the apps deployed there?) and tests them with read-only SQL across any "
        "striim_mon_* table."),
        ("Every insight must cite at least one query that succeeded, or it is sent back. Insights "
        "are info or warning only."),
        ("Insights stay open until someone resolves them; they don't close by themselves like "
        "alerts."),
    )
    reads_tables = ("any striim_mon_* table",)
    ai_usage = (
        "Entirely model-driven, in a bounded LangGraph tool loop (max_steps turns, max_queries "
        "queries, the agent's cost budget). Quality depends on the model: assign a stronger model "
        "to this agent for better insights."
    )
    parameters = (
        ParamDoc("sweep_lookback_hours", 168, "History the weekly sweep examines."),
        ParamDoc("lookback_hours", 24, "History examined when triggered by new alerts."),
        ParamDoc("max_insights", 3, "Most insights filed per run."),
        ParamDoc("max_queries", 10, "Most SQL queries per run."),
        ParamDoc("max_steps", 10, "Most model turns per run."),
    )

    async def run(self, ctx: AgentContext) -> list[Finding]:
        params = ctx.params
        if not any(t.startswith("striim_mon_") for t in await available_tables(ctx.data_source)):
            raise NoApplicableChecksError(
                "no striim_mon_* tables in the configured schema/dataset — check the data source"
            )

        alerts = [f for f in ctx.open_findings if f.kind == "alert" and f.agent_key != self.key]
        own = [f for f in ctx.open_findings if f.agent_key == self.key]
        sweep = ctx.trigger != "findings" or not alerts
        hours = int(params.get("sweep_lookback_hours", 168) if sweep else params.get("lookback_hours", 24))
        max_insights = int(params.get("max_insights", 3))

        terminal = TerminalTool(
            name="submit_insights",
            description=(
                "Submit the correlations your queries support (an empty list is a fine answer). "
                "Call exactly once, at the end."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "insights": {
                        "type": "array",
                        "maxItems": max_insights,
                        "items": {
                            "type": "object",
                            "properties": {
                                "title": {
                                    "type": "string",
                                    "description": "Short, specific, no counts or timestamps.",
                                },
                                "entity_type": {"type": "string", "enum": _ENTITY_TYPES},
                                "entity_name": {"type": "string"},
                                "severity": {"type": "string", "enum": sorted(_SEVERITIES)},
                                "summary": {
                                    "type": "string",
                                    "description": "The pattern, the numbers behind it, and how confident you are.",
                                },
                                "recommended_action": {"type": "string"},
                                "evidence_query_ids": {
                                    "type": "array",
                                    "items": {"type": "string"},
                                    "description": "ids (q1, q2, ...) of the queries that support this.",
                                },
                                "related_findings": {
                                    "type": "array",
                                    "items": {"type": "string"},
                                    "description": "Exact titles of the open findings this explains.",
                                },
                            },
                            "required": [
                                "title", "entity_type", "entity_name", "severity", "summary",
                                "recommended_action", "evidence_query_ids",
                            ],
                        },
                    }
                },
                "required": ["insights"],
            },
        )
        tools = WarehouseTools(ctx.data_source, max_queries=int(params.get("max_queries", 10)))

        async def validate(arguments: dict[str, Any]) -> str | None:
            insights = arguments.get("insights")
            if not isinstance(insights, list):
                return "insights must be a list."
            good = {q.id for q in tools.queries if q.error is None}
            for i, insight in enumerate(insights, start=1):
                if not isinstance(insight, dict):
                    return f"insight {i} is not an object."
                if insight.get("severity") not in _SEVERITIES:
                    return f"insight {i} has an invalid severity (use info or warning)."
                cited = set(insight.get("evidence_query_ids") or [])
                if not cited & good:
                    return (
                        f"insight {i} ('{insight.get('title', '')}') cites no successful query — "
                        "only report what a query you ran supports."
                    )
            return None

        system = (
            "You are a site-reliability analyst for a Striim data-streaming deployment. Other monitoring "
            "agents flag individual symptoms; your job is to find relationships between them and across "
            "the monitoring tables that a single-metric threshold can't see — for example a resource "
            "spike on a node that precedes backpressure or latency on apps deployed there, errors that "
            "begin when an app halts, or one source feeding several lagging targets. Form specific "
            "hypotheses, test each with SQL (compare timing: does A lead B, and how consistently?), and "
            "report only patterns the data supports, saying how strong the evidence is. Report nothing "
            "rather than speculate.\n"
            "An insight must tell the operator something none of the open alerts already says: a likely "
            "cause, a shared dependency, a timing relationship, or a trend. Restating alerts — even "
            "several at once, or noting they happen at the same time or on the same node — is not an "
            "insight unless you also show why that matters (e.g. other apps on that node are healthy, "
            "so the node isn't the problem). Quote numbers exactly as your queries returned them.\n\n"
            f"{WAREHOUSE_PRIMER}\nSQL dialect: {ctx.data_source.dialect}. Filter on batchdate to stay "
            f"within the last {hours} hours of the newest data (anchor on MAX(batchdate), not the clock)."
        )
        if sweep:
            task = (
                f"Weekly deep-dive: look across the last {hours} hours for recurring cross-table patterns "
                "— resource contention, latency regressions, chronic error sources, apps that repeatedly "
                "fail together."
            )
        else:
            task = (
                "New alerts were just raised. Investigate whether they share a cause or are related to "
                f"each other, using the last {hours} hours of data."
            )
        user = (
            f"{task}\n\nOpen alerts from the other agents:\n"
            + data_block("open_alerts", format_open_findings(alerts, limit=30))
            + "\n\nInsights you reported earlier that are still open (don't repeat these; reuse the exact "
            "title only if you have materially new evidence for one):\n"
            + data_block("your_open_insights", format_open_findings(own, limit=15))
            + f"\n\nFinish by calling submit_insights with at most {max_insights} insight(s)."
        )

        loop = await run_tool_loop(
            ctx.model_router,
            system=system,
            user=user,
            tools=tools,
            terminal=terminal,
            max_steps=int(params.get("max_steps", 10)),
            max_tokens=3000,
            validate=validate,
        )
        if loop.result is None:
            return []

        by_id = {q.id: q for q in loop.queries}
        # Only link to alerts that really are open — models also cite their own earlier insights.
        alert_titles = {f.title for f in ctx.open_findings if f.kind == "alert"}
        findings: list[Finding] = []
        for insight in loop.result.get("insights", [])[:max_insights]:
            cited = [by_id[q] for q in insight.get("evidence_query_ids") or [] if q in by_id]
            entity_type = insight.get("entity_type") if insight.get("entity_type") in _ENTITY_TYPES else "deployment"
            findings.append(
                Finding(
                    severity=Severity(insight["severity"]),
                    entity_type=entity_type,
                    entity_name=str(insight.get("entity_name") or "deployment")[:200],
                    title=str(insight.get("title") or "Cross-table correlation")[:300],
                    summary=str(insight.get("summary") or ""),
                    recommended_action=insight.get("recommended_action") or None,
                    kind=FindingKind.INSIGHT,
                    evidence={
                        "queries": [q.as_evidence() for q in cited],
                        "related_findings": [
                            t for t in (insight.get("related_findings") or []) if t in alert_titles
                        ][:10],
                        "trigger": "weekly sweep" if sweep else "new alerts",
                        "lookback_hours": hours,
                        "queries_run": len(loop.queries),
                    },
                )
            )
        return findings
