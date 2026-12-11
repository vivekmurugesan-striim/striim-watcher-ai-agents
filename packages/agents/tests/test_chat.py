"""Chat answers: topic context, real snapshot SQL against a seeded schema,
scripted model."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from sw_agents.chat import (
    SNAPSHOT_ROWS,
    answer_chat,
    format_agents,
    format_findings,
    warehouse_snapshot,
)
from tests.fakes import ScriptedModelRouter
from tests.warehouse import adapter_for, ago, drop, seed

pytestmark = pytest.mark.asyncio

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)


def _finding(title: str, severity: str = "warning", status: str = "new", minutes_ago: int = 0) -> dict:
    return {
        "agent": "Replication Pipeline Agent", "status": status, "severity": severity, "kind": "alert",
        "entity_type": "application", "entity_name": "admin.Orders", "title": title, "summary": "s",
        "recommended_action": "Restart it." if severity == "critical" else None,
        "first_seen_at": NOW - timedelta(hours=1), "last_seen_at": NOW - timedelta(minutes=minutes_ago),
        "occurrence_count": 3,
    }


AGENT = {
    "name": "Log & Alert Triage Agent", "key": "log-triage", "category": "logs", "enabled": True,
    "registered": True, "description": "Groups log errors.", "schedule_cron": "*/30 * * * *",
    "next_run_at": "2026-12-03 12:30 UTC", "open_findings": 1,
    "recent_runs": [{"started_at": NOW, "status": "error", "duration_seconds": 12.0, "cost_usd": 0.0012,
                     "error": "warehouse timed out"}],
}


def test_findings_are_listed_open_and_most_severe_first():
    text = format_findings(
        [
            _finding("resolved one", status="resolved"),
            _finding("older warning", minutes_ago=30),
            _finding("newer warning"),
            _finding("the critical one", severity="critical", minutes_ago=60),
        ]
    )
    titles = [line.split('"')[1] for line in text.splitlines()]
    assert titles == ["the critical one", "newer warning", "older warning", "resolved one"]
    assert "Recommended: Restart it." in text.splitlines()[0]
    assert format_findings([]) == "(no findings)"


def test_agent_profiles_include_recent_runs():
    text = format_agents([AGENT, {**AGENT, "name": "Old", "registered": False, "recent_runs": []}])
    assert "## Log & Alert Triage Agent (key log-triage, logs, enabled)" in text
    assert "error, took 12s, ~$0.0012, error: warehouse timed out" in text
    assert "(key log-triage, logs, not registered in code)" in text and "No runs yet." in text


@pytest.fixture
async def schema():
    name = await seed(
        {
            "striim_mon_node_cluster": [
                {"batchdate": ago(m), "nodename": "node-1", "cpurate": 41 + m, "freemem": "1Gb"}
                for m in (0, 5, 10)
            ],
            "striim_mon_appdetail": [
                {"batchdate": ago(0), "appName": f"admin.App{i}", "appStatus": "RUNNING"}
                for i in range(SNAPSHOT_ROWS + 5)
            ],
        }
    )
    yield name
    await drop(name)


async def test_snapshot_reads_only_the_latest_poll(schema: str):
    text, summary = await warehouse_snapshot(adapter_for(schema), "resources")
    node_section = text.split("### ")[1]
    assert node_section.startswith("striim_mon_node_cluster (latest poll")
    assert ",41," in node_section and ",46," not in node_section and "batchdate" not in node_section
    assert "### striim_mon_system_configuration\n(table not in the warehouse)" in text
    assert summary.startswith("Resources: latest poll of striim_mon_node_cluster ")


async def test_snapshot_says_when_rows_were_cut(schema: str):
    text, _ = await warehouse_snapshot(adapter_for(schema), "pipelines")
    appdetail = text.split("### ")[1]
    assert appdetail.count("admin.App") == SNAPSHOT_ROWS
    assert f"first {SNAPSHOT_ROWS} only" in appdetail


async def test_answer_uses_only_the_selected_topics(schema: str):
    router = ScriptedModelRouter([[("answer", {"answer": "**node-1** is idle."})]])
    result = await answer_chat(
        router, adapter_for(schema),  # type: ignore[arg-type]
        scopes=["agents", "resources"],
        findings=[_finding("should not appear")],
        agents=[AGENT],
        history=[("What's running?", "Everything.")],
        question="How busy are the nodes?",
    )
    assert result.answer == "**node-1** is idle." and result.queries == []
    assert result.context[0] == "Agents: 1 agents with their recent runs"
    assert result.context[1].startswith("Resources: latest poll of striim_mon_node_cluster")
    prompt = router.requests[0]["messages"][1]["content"]
    assert "about: Agents, Resources" in prompt
    assert "<agents>" in prompt and "<resources>" in prompt and "should not appear" not in prompt
    assert "Q: What's running?\nA: Everything." in prompt and "How busy are the nodes?" in prompt


async def test_a_focus_finding_is_quoted_with_its_evidence(schema: str):
    router = ScriptedModelRouter([[("answer", {"answer": "Restart admin.Orders."})]])
    result = await answer_chat(
        router, adapter_for(schema),  # type: ignore[arg-type]
        scopes=["findings"],
        findings=[_finding("crashed", severity="critical"), _finding("fixed", status="resolved")],
        focus_finding={**_finding("crashed", severity="critical"), "evidence": {"sample_message": "CRASH at 11:58"}},
        history=[],
        question="How do I fix this?",
    )
    assert result.context == ["Finding: crashed", "Findings: 1 open, 1 recently resolved"]
    prompt = router.requests[0]["messages"][1]["content"]
    assert "<focus_finding>" in prompt and "CRASH at 11:58" in prompt
