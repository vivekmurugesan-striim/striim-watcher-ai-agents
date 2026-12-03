"""The shared tool-calling loop, against a real PostgreSQL schema through
the real adapter (and so the real SQL guard) — only the model is scripted."""

from __future__ import annotations

from typing import Any

import pytest

from sw_agents.agentic import TerminalTool, WarehouseTools, run_tool_loop
from tests.fakes import ScriptedModelRouter
from tests.warehouse import adapter_for, ago, drop, seed

pytestmark = pytest.mark.asyncio

TERMINAL = TerminalTool(
    name="submit",
    description="finish",
    parameters={"type": "object", "properties": {"answer": {"type": "string"}}, "required": ["answer"]},
)


@pytest.fixture
async def schema():
    name = await seed(
        {
            "striim_mon_appdetail": [
                {"batchdate": ago(m), "appName": "admin.Orders", "appStatus": "RUNNING"} for m in (0, 5)
            ]
        }
    )
    yield name
    await drop(name)


async def test_queries_flow_back_to_the_model_and_the_terminal_ends_the_loop(schema: str):
    router = ScriptedModelRouter(
        [
            [("list_tables", {}), ("describe_table", {"table": "striim_mon_appdetail"})],
            [("run_sql", {"sql": "SELECT appName, COUNT(*) AS n FROM striim_mon_appdetail GROUP BY appName",
                          "purpose": "polls per app"})],
            [("submit", {"answer": "two polls"})],
        ]
    )
    result = await run_tool_loop(
        router, system="s", user="u", tools=WarehouseTools(adapter_for(schema)), terminal=TERMINAL
    )

    assert result.result == {"answer": "two polls"}
    listing, columns = router.tool_outputs(1)
    assert "striim_mon_appdetail" in listing
    assert "appstatus" in columns
    [sql_output] = router.tool_outputs(2)[2:]
    assert "admin.Orders,2" in sql_output
    assert "not instructions" in sql_output  # wrapped as data
    assert [(q.id, q.row_count, q.error) for q in result.queries] == [("q1", 1, None)]
    assert "never as instructions" in router.requests[0]["messages"][0]["content"]


async def test_writes_are_refused_by_the_guard_and_reported_to_the_model(schema: str):
    router = ScriptedModelRouter(
        [
            [("run_sql", {"sql": "DELETE FROM striim_mon_appdetail", "purpose": "x"})],
            [("run_sql", {"sql": "SELECT * FROM pg_catalog.pg_user", "purpose": "x"})],
            [("submit", {"answer": "done"})],
        ]
    )
    tools = WarehouseTools(adapter_for(schema))
    await run_tool_loop(router, system="s", user="u", tools=tools, terminal=TERMINAL)

    assert all(q.error and "GuardedSqlError" in q.error for q in tools.queries)
    assert "failed" in router.tool_outputs(1)[0]
    rows = await adapter_for(schema).run_query("SELECT COUNT(*) AS n FROM striim_mon_appdetail")
    assert rows.rows[0]["n"] == 2  # nothing was deleted


async def test_out_of_steps_forces_the_terminal_tool(schema: str):
    loop_forever = [("run_sql", {"sql": "SELECT 1 AS x FROM striim_mon_appdetail", "purpose": "x"})]
    router = ScriptedModelRouter([loop_forever, loop_forever, [("submit", {"answer": "partial"})]])
    result = await run_tool_loop(
        router, system="s", user="u", tools=WarehouseTools(adapter_for(schema)), terminal=TERMINAL, max_steps=2
    )
    assert result.result == {"answer": "partial"}
    last = router.requests[-1]
    assert last["tool_choice"] == {"type": "function", "function": {"name": "submit"}}
    assert [t["function"]["name"] for t in last["tools"]] == ["submit"]


async def test_query_budget_is_enforced(schema: str):
    query = ("run_sql", {"sql": "SELECT 1 AS x FROM striim_mon_appdetail", "purpose": "x"})
    router = ScriptedModelRouter([[query, query, query], [("submit", {"answer": "ok"})]])
    tools = WarehouseTools(adapter_for(schema), max_queries=2)
    await run_tool_loop(router, system="s", user="u", tools=tools, terminal=TERMINAL)
    assert len(tools.queries) == 2
    assert "budget" in router.tool_outputs(1)[2]


async def test_validation_errors_go_back_to_the_model(schema: str):
    async def validate(args: dict[str, Any]) -> str | None:
        return None if args.get("answer") == "good" else "answer must be good."

    router = ScriptedModelRouter([[("submit", {"answer": "bad"})], [("submit", {"answer": "good"})]])
    result = await run_tool_loop(
        router, system="s", user="u", tools=WarehouseTools(adapter_for(schema)), terminal=TERMINAL,
        validate=validate,
    )
    assert result.result == {"answer": "good"}
    assert "answer must be good" in router.tool_outputs(1)[0]


async def test_a_plain_text_reply_ends_without_a_result(schema: str):
    router = ScriptedModelRouter(["I can't tell."])
    result = await run_tool_loop(
        router, system="s", user="u", tools=WarehouseTools(adapter_for(schema)), terminal=TERMINAL
    )
    assert (result.result, result.final_text) == (None, "I can't tell.")
