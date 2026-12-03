"""Log & Alert Triage Agent against a seeded ``striim_mon_log_watcher``:
real clustering, baseline and SQL; only the model's triage is scripted."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from sw_agents.base import AgentContext, Finding, OpenFinding, Severity
from sw_agents.builtin.log_triage import LogTriageAgent
from sw_agents.deterministic import NoApplicableChecksError
from tests.fakes import ScriptedModelRouter
from tests.warehouse import adapter_for, ago, drop, seed

pytestmark = pytest.mark.asyncio

MONITORING_ERR = "RMIWebSocket-{} com.webaction.web.api.MonitoringAPI.getStats (MonitoringAPI.java:812)"
CONNECT_ERR = "Async-Sender com.webaction.proc.KafkaWriter.send (KafkaWriter.java:77)"


def _log(minutes_ago: float, level: str, message: str, app: str = "N/A", server: str = "S1") -> dict[str, Any]:
    return {
        "batchdate": ago(minutes_ago),
        "log_date": ago(minutes_ago + 1),
        "server": server,
        "appName": app,
        "log_level": level,
        "message": message,
        "contextbuffertext": "java.net.ConnectException: Connection refused\n\tat ...",
    }


LOGS = [
    # A long-running noisy error: in the baseline AND bursting now (12 in window) -> cluster, not new
    *[_log(60 * 24 * 3 + i, "ERROR", MONITORING_ERR.format(i % 5)) for i in range(3)],
    *[_log(i % 10, "ERROR", MONITORING_ERR.format(i % 5)) for i in range(12)],
    # A never-before-seen error on one app, only twice -> cluster because it's new
    *[_log(m, "ERROR", CONNECT_ERR, app="admin.Orders") for m in (2, 4)],
    # Seen before and quiet now (3 < burst threshold) -> nothing
    *[_log(60 * 24 * 2, "ERROR", "Thread-1 com.x.Quiet.tick (Quiet.java:1)")],
    *[_log(m, "ERROR", "Thread-1 com.x.Quiet.tick (Quiet.java:1)") for m in (1, 2, 3)],
    # Smart Alert burst with live numbers -> one cluster on the app it names
    *[_log(60 * 24 * 5, "Application_Halted:admin.Billing", "Application admin.Billing halted")],
    *[_log(m, "Application_Halted:admin.Billing", "Application admin.Billing halted") for m in range(10)],
    # INFO is ignored however loud
    *[_log(m, "INFO", "Thread-9 com.x.Chatty.say (Chatty.java:1)") for m in range(20)],
    # Outside the 15-minute window
    *[_log(40, "ERROR", "Thread-1 com.x.Old.fail (Old.java:1)") for _ in range(30)],
]


async def _run(logs: list[dict[str, Any]], router: ScriptedModelRouter, **kwargs: Any) -> list[Finding]:
    schema = await seed({"striim_mon_log_watcher": logs})
    try:
        ctx = AgentContext(data_source=adapter_for(schema), model_router=router, **kwargs)  # type: ignore[arg-type]
        return await LogTriageAgent().run(ctx)
    finally:
        await drop(schema)


def _triage_all(messages: list[dict[str, Any]]) -> list[tuple[str, dict[str, Any]]]:
    """Scripted model: marks every cluster in the prompt critical."""
    prompt = messages[1]["content"]
    ids = [line.split(":", 1)[0] for line in prompt.splitlines() if line[:1] == "c" and line[1:2].isdigit()]
    return [("submit_triage", {"clusters": [
        {"cluster_id": i, "severity": "critical", "summary": f"model says {i}", "recommended_action": "restart",
         "related_findings": ["admin.Billing: application not running"]}
        for i in ids
    ]})]


async def test_clusters_bursts_and_new_signatures_and_triages_them():
    router = ScriptedModelRouter([_triage_all])
    findings = await _run(LOGS, router)

    by_title = {f.title: f for f in findings}
    assert set(by_title) == {
        "admin.Orders: KafkaWriter.send errors",  # new
        "S1: MonitoringAPI.getStats errors",  # burst
        "admin.Billing: Application_Halted alerts",  # burst
    }
    new = by_title["admin.Orders: KafkaWriter.send errors"]
    assert new.evidence["new_signature"] is True and new.evidence["count_in_window"] == 2
    assert new.entity_type == "application" and new.evidence["app_name"] == "admin.Orders"
    burst = by_title["S1: MonitoringAPI.getStats errors"]
    assert burst.evidence["new_signature"] is False and burst.evidence["count_in_window"] == 12
    assert all(f.severity is Severity.CRITICAL and f.summary.startswith("model says") for f in findings)
    assert all(f.evidence["triaged_by_model"] for f in findings)
    assert by_title["admin.Billing: Application_Halted alerts"].evidence["related_findings"] == [
        "admin.Billing: application not running"
    ]
    # The new signature is listed first for the model.
    assert "c1: application admin.Orders" in router.requests[0]["messages"][1]["content"]


async def test_already_triaged_clusters_reuse_their_explanation_without_a_model_call():
    now = datetime.now(UTC)
    previous = [
        OpenFinding(
            agent_key="log-triage", severity=sev, kind="alert", entity_type=et, entity_name=en, title=t,
            summary="earlier explanation", recommended_action="earlier action", first_seen_at=now,
            last_seen_at=now, evidence={"triaged_by_model": True, "related_findings": ["x"]},
        )
        for sev, et, en, t in [
            ("warning", "application", "admin.Orders", "admin.Orders: KafkaWriter.send errors"),
            ("info", "node", "S1", "S1: MonitoringAPI.getStats errors"),
            ("critical", "application", "admin.Billing", "admin.Billing: Application_Halted alerts"),
        ]
    ]
    router = ScriptedModelRouter([])  # any model call would fail the test
    findings = await _run(LOGS, router, open_findings=previous)
    assert router.requests == []
    assert {f.title: f.severity.value for f in findings} == {
        "admin.Orders: KafkaWriter.send errors": "warning",
        "S1: MonitoringAPI.getStats errors": "info",
        "admin.Billing: Application_Halted alerts": "critical",
    }
    assert all(f.summary == "earlier explanation" and f.evidence["related_findings"] == ["x"] for f in findings)


async def test_model_failure_falls_back_to_factual_text_and_retries_next_time():
    router = ScriptedModelRouter([], raise_error=RuntimeError("provider down"))
    findings = await _run(LOGS, router)
    assert len(findings) == 3
    assert all(not f.evidence["triaged_by_model"] for f in findings)
    new = next(f for f in findings if f.evidence["new_signature"])
    assert new.severity is Severity.WARNING and "not seen in the baseline" in new.summary


async def test_quiet_logs_cost_no_model_call():
    router = ScriptedModelRouter([])
    quiet = [_log(60 * 24, "ERROR", "Thread-1 com.x.Quiet.tick (Quiet.java:1)"), _log(1, "ERROR", "Thread-1 com.x.Quiet.tick (Quiet.java:1)")]
    assert await _run(quiet, router) == []
    assert router.requests == []


async def test_no_history_means_novelty_is_unknown_not_universal():
    router = ScriptedModelRouter([])
    only_now = [_log(1, "ERROR", CONNECT_ERR, app="admin.Orders") for _ in range(3)]
    assert await _run(only_now, router) == []  # below the burst threshold, and "new" can't be judged


async def test_missing_log_table_fails_loudly():
    schema = await seed({"striim_mon_appdetail": []})
    try:
        ctx = AgentContext(data_source=adapter_for(schema), model_router=ScriptedModelRouter([]))  # type: ignore[arg-type]
        with pytest.raises(NoApplicableChecksError):
            await LogTriageAgent().run(ctx)
    finally:
        await drop(schema)
