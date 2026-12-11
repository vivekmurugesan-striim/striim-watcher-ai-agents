"""Cross-Table Correlator and follow-up answers: real SQL against a seeded
schema, scripted model."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from sw_agents.base import AgentContext, FindingKind, OpenFinding, Severity
from sw_agents.builtin.correlator import CrossTableCorrelatorAgent
from sw_agents.deterministic import NoApplicableChecksError
from sw_agents.followup import answer_follow_up
from tests.fakes import ScriptedModelRouter
from tests.warehouse import adapter_for, ago, drop, seed

pytestmark = pytest.mark.asyncio

NODE_SQL = "SELECT nodename, MAX(cpurate) AS peak FROM striim_mon_node_cluster GROUP BY nodename"


def _alert(title: str, agent: str = "replication-pipeline") -> OpenFinding:
    now = datetime.now(UTC)
    return OpenFinding(
        agent_key=agent, severity="warning", kind="alert", entity_type="application", entity_name="admin.Orders",
        title=title, summary="s", recommended_action=None, first_seen_at=now, last_seen_at=now,
    )


@pytest.fixture
async def schema():
    name = await seed(
        {
            "striim_mon_node_cluster": [
                {"batchdate": ago(m), "nodename": "node-1", "cpurate": 90 if m < 20 else 10, "freemem": "1Gb"}
                for m in range(0, 60, 5)
            ],
            "striim_mon_appdetail": [
                {"batchdate": ago(m), "appName": "admin.Orders", "appStatus": "RUNNING",
                 "isBackpressured": m < 15, "deploymentOn": "node-1"}
                for m in range(0, 60, 5)
            ],
        }
    )
    yield name
    await drop(name)


INSIGHT = {
    "title": "CPU saturation on node-1 precedes admin.Orders backpressure",
    "entity_type": "node",
    "entity_name": "node-1",
    "severity": "warning",
    "summary": "CPU hit 90% five minutes before backpressure began.",
    "recommended_action": "Move admin.Orders off node-1.",
    "evidence_query_ids": ["q1"],
    "related_findings": ["admin.Orders: sustained backpressure", "CPU saturation on node-1 precedes admin.Orders backpressure"],
}


async def test_triggered_run_tests_a_hypothesis_and_reports_a_cited_insight(schema: str):
    router = ScriptedModelRouter(
        [
            [("run_sql", {"sql": NODE_SQL, "purpose": "node CPU peaks"})],
            [("submit_insights", {"insights": [INSIGHT]})],
        ]
    )
    ctx = AgentContext(
        data_source=adapter_for(schema), model_router=router,  # type: ignore[arg-type]
        open_findings=[_alert("admin.Orders: sustained backpressure"), _alert("admin.Orders: high latency")],
        trigger="findings",
    )
    [finding] = await CrossTableCorrelatorAgent().run(ctx)

    assert finding.kind is FindingKind.INSIGHT and finding.severity is Severity.WARNING
    assert (finding.entity_type, finding.entity_name) == ("node", "node-1")
    assert finding.evidence["trigger"] == "new alerts" and finding.evidence["lookback_hours"] == 24
    assert finding.evidence["related_findings"] == ["admin.Orders: sustained backpressure"]  # not itself
    [query] = finding.evidence["queries"]
    assert query["sql"] == NODE_SQL and query["row_count"] == 1
    assert query["sample_rows"] == [{"nodename": "node-1", "peak": 90.0}]  # NUMERIC, as in StriimWatcher's DDL
    prompt = router.requests[0]["messages"][1]["content"]
    assert "admin.Orders: sustained backpressure" in prompt and "<open_alerts>" in prompt


async def test_an_insight_without_supporting_evidence_is_sent_back(schema: str):
    uncited = {**INSIGHT, "evidence_query_ids": ["q9"]}
    router = ScriptedModelRouter(
        [
            [("submit_insights", {"insights": [uncited]})],
            [("submit_insights", {"insights": []})],
        ]
    )
    ctx = AgentContext(data_source=adapter_for(schema), model_router=router)  # type: ignore[arg-type]
    assert await CrossTableCorrelatorAgent().run(ctx) == []
    assert "cites no successful query" in router.tool_outputs(1)[0]
    assert "Weekly deep-dive" in router.requests[0]["messages"][1]["content"]


async def test_no_striimwatcher_tables_fails_loudly():
    name = await seed({})
    try:
        ctx = AgentContext(data_source=adapter_for(name), model_router=ScriptedModelRouter([]))  # type: ignore[arg-type]
        with pytest.raises(NoApplicableChecksError):
            await CrossTableCorrelatorAgent().run(ctx)
    finally:
        await drop(name)


async def test_follow_up_answers_with_its_queries(schema: str):
    router = ScriptedModelRouter(
        [
            [("run_sql", {"sql": NODE_SQL, "purpose": "peak CPU"})],
            [("answer", {"answer": "Yes — node-1 peaked at 90%.", "evidence_query_ids": ["q1"]})],
        ]
    )
    result = await answer_follow_up(
        router, adapter_for(schema),  # type: ignore[arg-type]
        finding={"title": "admin.Orders: sustained backpressure"},
        history=[("Is this new?", "No, it started an hour ago.")],
        question="Was the node busy?",
    )
    assert result.answer == "Yes — node-1 peaked at 90%."
    assert [q.sql for q in result.queries] == [NODE_SQL]
    prompt = router.requests[0]["messages"][1]["content"]
    assert "Is this new?" in prompt and "Was the node busy?" in prompt


async def test_follow_up_without_an_answer_call_uses_the_reply_text(schema: str):
    router = ScriptedModelRouter(["The data doesn't cover that."])
    result = await answer_follow_up(
        router, adapter_for(schema), finding={}, history=[], question="?"  # type: ignore[arg-type]
    )
    assert result.answer == "The data doesn't cover that."


async def test_insights_cannot_claim_critical_severity(schema: str):
    router = ScriptedModelRouter(
        [
            [("run_sql", {"sql": NODE_SQL, "purpose": "peaks"})],
            [("submit_insights", {"insights": [{**INSIGHT, "severity": "critical"}]})],
            [("submit_insights", {"insights": [INSIGHT]})],
        ]
    )
    ctx = AgentContext(data_source=adapter_for(schema), model_router=router)  # type: ignore[arg-type]
    [finding] = await CrossTableCorrelatorAgent().run(ctx)
    assert finding.severity is Severity.WARNING
    assert "use info or warning" in router.tool_outputs(2)[-1]

