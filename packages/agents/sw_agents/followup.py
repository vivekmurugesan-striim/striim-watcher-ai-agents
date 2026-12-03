"""Answers a follow-up question about one finding ("is this new?", "which
other apps run on that node?"), with the same guarded warehouse tools the
reasoning agents use, so an answer can cite the queries behind it."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from connectors.base import DataSourceAdapter
from modelrouter.router import ModelRouter

from sw_agents.agentic import (
    WAREHOUSE_PRIMER,
    QueryRecord,
    TerminalTool,
    WarehouseTools,
    data_block,
    run_tool_loop,
)


@dataclass
class FollowUpAnswer:
    answer: str
    queries: list[QueryRecord]


_TERMINAL = TerminalTool(
    name="answer",
    description="Give your final answer to the operator's question. Call exactly once.",
    parameters={
        "type": "object",
        "properties": {
            "answer": {
                "type": "string",
                "description": "A direct answer in plain language; cite numbers from your queries.",
            },
            "evidence_query_ids": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["answer"],
    },
)


async def answer_follow_up(
    router: ModelRouter,
    adapter: DataSourceAdapter,
    *,
    finding: dict[str, Any],
    history: list[tuple[str, str]],
    question: str,
    max_steps: int = 6,
) -> FollowUpAnswer:
    system = (
        "You answer an operator's follow-up question about one monitoring finding from a Striim "
        "data-streaming deployment. Query the warehouse when the answer depends on data; say plainly "
        "when the data can't answer it. Be concise.\n\n"
        f"{WAREHOUSE_PRIMER}\nSQL dialect: {adapter.dialect}."
    )
    earlier = "\n".join(f"Q: {q}\nA: {a}" for q, a in history[-5:]) or "(none)"
    user = (
        "The finding:\n"
        + data_block("finding", json.dumps(finding, default=str, indent=1)[:6000])
        + "\n\nEarlier questions about it:\n"
        + data_block("earlier_questions", earlier)
        + f"\n\nThe operator asks: {question}"
    )
    loop = await run_tool_loop(
        router,
        system=system,
        user=user,
        tools=WarehouseTools(adapter, max_queries=6),
        terminal=_TERMINAL,
        max_steps=max_steps,
    )
    if loop.result is not None and str(loop.result.get("answer", "")).strip():
        cited = set(loop.result.get("evidence_query_ids") or [])
        queries = [q for q in loop.queries if q.id in cited] or loop.queries
        return FollowUpAnswer(answer=str(loop.result["answer"]).strip(), queries=queries)
    text = loop.final_text.strip() or "I couldn't reach an answer within this question's query budget."
    return FollowUpAnswer(answer=text, queries=loop.queries)
