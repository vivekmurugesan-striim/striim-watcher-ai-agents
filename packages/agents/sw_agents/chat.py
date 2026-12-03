"""Answers questions from the Chat screen ("summarize the open findings",
"why did the triage agent fail?", "how do I fix the Oracle CDC lag?").

The operator picks which topics a question is about. Each topic adds a block
of current data to the prompt:

* findings and agents come from the app database (the caller formats them
  with :func:`format_findings` / :func:`format_agents`);
* pipelines, resources and connectors are each a fresh snapshot of the
  latest poll in a few StriimWatcher tables (:func:`warehouse_snapshot`).

The model can still query the warehouse through the same guarded tools the
reasoning agents use when the snapshot doesn't answer the question, and the
answer cites those queries.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from connectors.base import DataSourceAdapter
from modelrouter.router import ModelRouter

from sw_agents.agentic import (
    WAREHOUSE_PRIMER,
    QueryRecord,
    TerminalTool,
    WarehouseTools,
    _cell,
    data_block,
    run_tool_loop,
)
from sw_agents.deterministic import available_tables, latest_batchdate
from sw_agents.parsing import sql_timestamp

SCOPE_LABELS: dict[str, str] = {
    "findings": "Findings",
    "agents": "Agents",
    "pipelines": "Pipelines",
    "resources": "Resources",
    "connectors": "Connectors",
}

#: The tables behind each warehouse topic, with an optional filter on their
#: latest poll. Mirrors what the Pipelines, Resources and Connectors screens read.
SCOPE_TABLES: dict[str, list[tuple[str, str | None]]] = {
    "pipelines": [("striim_mon_appdetail", None), ("striim_mon_lee", None)],
    "resources": [
        ("striim_mon_node_cluster", None),
        ("striim_mon_node_applications", None),
        ("striim_mon_system_configuration", "configType IN ('MEMORY', 'DISK_SPACE')"),
    ],
    "connectors": [("striim_mon_source_information", None), ("striim_mon_target_information", None)],
}

SNAPSHOT_ROWS = 60
SNAPSHOT_CELL_CHARS = 120


@dataclass
class ChatAnswer:
    answer: str
    queries: list[QueryRecord]
    #: One line per topic saying what data went into the prompt.
    context: list[str] = field(default_factory=list)


_TERMINAL = TerminalTool(
    name="answer",
    description="Give your final answer to the operator. Call exactly once.",
    parameters={
        "type": "object",
        "properties": {
            "answer": {
                "type": "string",
                "description": (
                    "The answer, in concise Markdown (short paragraphs, bullet or numbered lists, "
                    "**bold** for names). Cite numbers from the data."
                ),
            },
            "evidence_query_ids": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["answer"],
    },
)


def format_findings(findings: list[dict[str, Any]], limit: int = 120) -> str:
    """One line per finding, open ones first, most severe and most recent first."""
    severity_order = {"critical": 0, "warning": 1, "info": 2}
    ranked = sorted(
        findings,
        key=lambda f: (
            f["status"] == "resolved",
            severity_order.get(f["severity"], 3),
            -f["last_seen_at"].timestamp(),
        ),
    )
    lines = []
    for f in ranked[:limit]:
        line = (
            f"- [{f['status']}] {f['severity']} {f['kind']} \"{f['title']}\" on {f['entity_type']} "
            f"{f['entity_name']} (by {f['agent']}; first seen {f['first_seen_at']:%Y-%m-%d %H:%M} UTC, "
            f"last seen {f['last_seen_at']:%Y-%m-%d %H:%M} UTC, seen {f['occurrence_count']}x): "
            f"{f['summary'][:400]}"
        )
        if f.get("recommended_action"):
            line += f" Recommended: {f['recommended_action'][:300]}"
        lines.append(line)
    if len(ranked) > limit:
        lines.append(f"- ... and {len(ranked) - limit} more")
    return "\n".join(lines) or "(no findings)"


def format_agents(agents: list[dict[str, Any]]) -> str:
    """A short profile of each agent with its recent runs."""
    blocks = []
    for a in agents:
        state = "enabled" if a["enabled"] else "paused"
        if not a.get("registered", True):
            state = "not registered in code"
        lines = [
            f"## {a['name']} (key {a['key']}, {a['category']}, {state})",
            f"What it does: {a['description']}",
            f"Schedule (cron, UTC): {a['schedule_cron']}; next run: {a.get('next_run_at') or 'none'}",
            f"Open findings: {a.get('open_findings', 0)}",
        ]
        runs = a.get("recent_runs") or []
        if runs:
            lines.append("Recent runs (newest first):")
            for r in runs:
                detail = f"  - {r['started_at']:%Y-%m-%d %H:%M} UTC {r['status']}"
                if r.get("duration_seconds") is not None:
                    detail += f", took {r['duration_seconds']:.0f}s"
                if r.get("cost_usd") is not None:
                    detail += f", ~${r['cost_usd']:.4f}"
                if r.get("error"):
                    detail += f", error: {r['error'][:300]}"
                lines.append(detail)
        else:
            lines.append("No runs yet.")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) or "(no agents)"


async def warehouse_snapshot(adapter: DataSourceAdapter, scope: str) -> tuple[str, str]:
    """The latest poll of each table behind ``scope``, as compact CSV, and a
    one-line description of what was read."""
    present = await available_tables(adapter)
    sections: list[str] = []
    notes: list[str] = []
    for table, condition in SCOPE_TABLES[scope]:
        if table not in present:
            sections.append(f"### {table}\n(table not in the warehouse)")
            continue
        try:
            latest = await latest_batchdate(adapter, table)
            if latest is None:
                sections.append(f"### {table}\n(no rows)")
                continue
            where = f"batchdate >= '{sql_timestamp(latest)}'"
            if condition:
                where += f" AND {condition}"
            # One extra row says whether the snapshot was cut short.
            result = await adapter.run_query(
                f"SELECT * FROM {table} WHERE {where}", row_limit=SNAPSHOT_ROWS + 1, timeout_seconds=60
            )
        except Exception as exc:  # noqa: BLE001 - one unreadable table shouldn't sink the answer
            sections.append(f"### {table}\n(couldn't read it: {type(exc).__name__})")
            continue
        columns = [c for c in result.columns if c.lower() != "batchdate"]
        shown = result.rows[:SNAPSHOT_ROWS]
        lines = [",".join(columns)]
        lines += [",".join(_cell(row.get(c), SNAPSHOT_CELL_CHARS) for c in columns) for row in shown]
        if len(result.rows) > SNAPSHOT_ROWS:
            lines.append(f"... more rows not shown (first {SNAPSHOT_ROWS} only); query for the rest")
        sections.append(f"### {table} (latest poll {latest:%Y-%m-%d %H:%M} UTC)\n" + "\n".join(lines))
        notes.append(f"{table} {latest:%H:%M} UTC")
    summary = f"{SCOPE_LABELS[scope]}: latest poll of " + (", ".join(notes) if notes else "no tables")
    return "\n\n".join(sections), summary


async def answer_chat(
    router: ModelRouter,
    adapter: DataSourceAdapter,
    *,
    scopes: list[str],
    findings: list[dict[str, Any]] | None = None,
    agents: list[dict[str, Any]] | None = None,
    focus_finding: dict[str, Any] | None = None,
    history: list[tuple[str, str]],
    question: str,
    max_steps: int = 4,
) -> ChatAnswer:
    context: list[str] = []
    blocks: list[str] = []
    if focus_finding is not None:
        blocks.append(
            "The operator is asking about this finding in particular:\n"
            + data_block("focus_finding", json.dumps(focus_finding, default=str, indent=1)[:8000])
        )
        context.append(f"Finding: {focus_finding.get('title', '')}")
    if "findings" in scopes:
        rows = findings or []
        open_count = sum(1 for f in rows if f["status"] != "resolved")
        blocks.append(
            "Findings (open ones, then those resolved in the last 7 days):\n"
            + data_block("findings", format_findings(rows))
        )
        context.append(f"Findings: {open_count} open, {len(rows) - open_count} recently resolved")
    if "agents" in scopes:
        rows = agents or []
        blocks.append("The monitoring agents:\n" + data_block("agents", format_agents(rows)))
        context.append(f"Agents: {len(rows)} agents with their recent runs")
    for scope in ("pipelines", "resources", "connectors"):
        if scope in scopes:
            text, summary = await warehouse_snapshot(adapter, scope)
            blocks.append(f"{SCOPE_LABELS[scope]} (warehouse snapshot):\n" + data_block(scope, text))
            context.append(summary)

    topics = ", ".join(SCOPE_LABELS[s] for s in scopes if s in SCOPE_LABELS) or "the deployment"
    system = (
        "You are the StriimWatcher assistant. Operators of a Striim data-streaming deployment ask you "
        "about the monitoring findings, the agents that produce them, and the current state of their "
        "pipelines, nodes and connectors. The data provided is current, so answer from it directly "
        "whenever it covers the question. Query the warehouse only for something it doesn't cover (history "
        "or trends, say); the tables and columns are described below, so go straight to run_sql rather "
        "than listing or describing tables first. Say plainly when nothing available can answer. When asked for "
        "remedies or recommendations, give concrete, prioritized steps specific to Striim (which app, "
        "component or node, what to check or change, and how to confirm it worked), and say which "
        "finding each step addresses. Be concise: summaries should group related findings rather than "
        "list every one. Format answers as Markdown.\n\n"
        f"{WAREHOUSE_PRIMER}\nSQL dialect: {adapter.dialect}."
    )
    earlier = "\n\n".join(f"Q: {q}\nA: {a[:1500]}" for q, a in history[-6:]) or "(none)"
    user = (
        f"The operator's question is about: {topics}.\n\n"
        + "\n\n".join(blocks)
        + "\n\nEarlier in this conversation:\n"
        + data_block("earlier_messages", earlier)
        + f"\n\nThe operator asks: {question}"
    )
    loop = await run_tool_loop(
        router,
        system=system,
        user=user,
        tools=WarehouseTools(adapter, max_queries=5),
        terminal=_TERMINAL,
        max_steps=max_steps,
        max_tokens=4096,
    )
    if loop.result is not None and str(loop.result.get("answer", "")).strip():
        cited = set(loop.result.get("evidence_query_ids") or [])
        queries = [q for q in loop.queries if q.id in cited] or loop.queries
        return ChatAnswer(str(loop.result["answer"]).strip(), queries, context)
    text = loop.final_text.strip() or "I couldn't reach an answer within this question's query budget."
    return ChatAnswer(text, loop.queries, context)
