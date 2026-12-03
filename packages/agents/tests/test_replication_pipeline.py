"""Runs the Replication Pipeline Agent's real SQL against seeded,
StriimWatcher-shaped PostgreSQL tables. Only the LLM phrasing call is a
double, and it returns nothing parseable, so every finding carries the
agent's own factual text — the assertions are about what was detected."""

from __future__ import annotations

import os
from datetime import timedelta
from typing import Any

import pytest

from sw_agents.base import AgentContext, Finding, Severity
from sw_agents.builtin.replication_pipeline import ReplicationPipelineAgent
from sw_agents.deterministic import NoApplicableChecksError
from tests.fakes import FakeModelRouter
from tests.warehouse import adapter_for, ago, drop, seed

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.skipif(not os.environ.get("PGHOST"), reason="set PGHOST (and PGPORT/...) to run these"),
]

POLLS = range(0, 65, 5)  # every 5 minutes for the last hour, like StriimWatcher's default


def _app_rows(app: str, status_at: Any, *, recovery: bool = False, **per_poll: Any) -> list[dict[str, Any]]:
    """One appdetail row per poll. ``status_at(minutes_ago)`` gives the status;
    other keyword args are either constants or functions of minutes_ago."""
    rows = []
    for m in POLLS:
        row = {
            "batchdate": ago(m),
            "appName": app,
            "appStatus": status_at(m),
            "isRecoveryEnabled": recovery,
            "deploymentOn": "node-1",
        }
        for column, value in per_poll.items():
            row[column] = value(m) if callable(value) else value
        rows.append(row)
    return rows


def _always(status: str):
    return lambda _m: status


APPDETAIL = [
    # CRASH for the last 20 minutes (5 polls) -> critical, not running
    *_app_rows("admin.Crashed", lambda m: "CRASH" if m <= 20 else "RUNNING", isBackpressured=False,
               totalInput=lambda m: 1000 - m, totalOutput=lambda m: 1000 - m),
    # backpressured for the last 20 minutes, data still moving -> sustained backpressure
    *_app_rows("admin.Backpressured", _always("RUNNING"), recovery=True,
               isBackpressured=lambda m: m <= 20, totalInput=lambda m: 5000 - m * 10,
               totalOutput=lambda m: 4000 - m * 10),
    # input rising, output flat for 40 minutes -> stalled output
    *_app_rows("admin.Stalled", _always("RUNNING"), isBackpressured=False,
               totalInput=lambda m: 9000 - m * 50, totalOutput=lambda m: 1000 if m <= 40 else 1000 - m),
    # everything moving, recovery on, checkpoint 90 minutes old -> checkpoints not advancing
    *_app_rows("admin.Healthy", _always("RUNNING"), recovery=True, isBackpressured=False,
               totalInput=lambda m: 7000 - m * 20, totalOutput=lambda m: 7000 - m * 20),
    # nothing arriving at all: idle, not stuck — and its stale checkpoint is expected
    *_app_rows("admin.Idle", _always("RUNNING"), recovery=True, isBackpressured=False,
               totalInput=100, totalOutput=100),
    # STOPPED is a legitimate state, not a failure
    *_app_rows("admin.Stopped", _always("STOPPED"), isBackpressured=False, totalInput=0, totalOutput=0),
    # crashed, but no longer in StriimWatcher's latest poll (undeployed) -> ignored
    *[
        {"batchdate": ago(m), "appName": "admin.Gone", "appStatus": "CRASH", "isBackpressured": False}
        for m in range(30, 65, 5)
    ],
    # real StriimWatcher data has rows with no app name: unattributable, so skipped
    *[{"batchdate": ago(m), "appName": None, "appStatus": "CRASH", "isBackpressured": True} for m in POLLS],
]

CHECKPOINTS = [
    {"batchdate": ago(90), "appName": "admin.Healthy", "checkpointRecordedTime": ago(90)},
    {"batchdate": ago(5), "appName": "admin.Backpressured", "checkpointRecordedTime": ago(5)},
    {"batchdate": ago(120), "appName": "admin.Idle", "checkpointRecordedTime": ago(120)},
]


def _lee_rows(source: str, target: str, avg_ms_at: Any) -> list[dict[str, Any]]:
    return [
        {
            "batchdate": ago(m),
            "sourceApp": "admin.Backpressured",
            "sourceName": source,
            "sourceType": "OracleReader",
            "targetApp": "admin.Backpressured",
            "targetName": target,
            "targetType": "BigQueryWriter",
            "avgLEE": avg_ms_at(m),
            "maxLEE": avg_ms_at(m) * 3 // 2,
        }
        for m in range(0, 35, 5)
    ]


LEE = [
    *_lee_rows("SrcWarn", "TgtWarn", lambda m: 10 * 60_000),  # 10 min sustained -> warning
    *_lee_rows("SrcCrit", "TgtCrit", lambda m: 20 * 60_000),  # 20 min sustained -> critical
    *_lee_rows("SrcSpike", "TgtSpike", lambda m: 8 * 60_000 if m == 0 else 30_000),  # one spike -> nothing
]


def _comparison(app: str, table: str, at_minutes: int, inserts: int, updates: int = 0) -> dict[str, Any]:
    return {
        "batchdate": ago(at_minutes),
        "appName": app,
        "sourceName": f"SRC.{table}",
        "targetName": f"tgt.{table}",
        "diffNumOfInserts": inserts,
        "diffNumOfUpdates": updates,
        "diffNumOfDeletes": 0,
        "diffNumOfPkupdates": 0,
    }


COMPARISON = [
    # admin.Healthy: gap grows 500 -> 5000; a third table is *ahead* (negative) and must not cancel it out
    _comparison("admin.Healthy", "ORDERS", 60, 400, 100),
    _comparison("admin.Healthy", "ITEMS", 60, 0),
    _comparison("admin.Healthy", "ORDERS", 0, 3000, 500),
    _comparison("admin.Healthy", "ITEMS", 0, 1500),
    _comparison("admin.Healthy", "AUDIT", 0, -3000),
    # admin.Backpressured: gap is closing 5000 -> 2000 -> nothing
    _comparison("admin.Backpressured", "ORDERS", 60, 5000),
    _comparison("admin.Backpressured", "ORDERS", 0, 2000),
]


async def _run(tables: dict[str, list[dict[str, Any]]], **params: Any) -> list[Finding]:
    schema = await seed(tables)
    try:
        ctx = AgentContext(data_source=adapter_for(schema), model_router=FakeModelRouter(response_text=""),
                           params=params)
        return await ReplicationPipelineAgent().run(ctx)
    finally:
        await drop(schema)


async def test_detects_every_pipeline_problem_and_nothing_else():
    findings = await _run(
        {
            "striim_mon_appdetail": APPDETAIL,
            "striim_mon_checkpoint_history": CHECKPOINTS,
            "striim_mon_lee": LEE,
            "striim_mon_table_comparison": COMPARISON,
        }
    )
    by_title = {f.title: f for f in findings}

    assert set(by_title) == {
        "admin.Crashed: application not running",
        "admin.Backpressured: sustained backpressure",
        "admin.Stalled: output stalled while input keeps arriving",
        "admin.Healthy: checkpoints not advancing",
        "SrcWarn → TgtWarn: high end-to-end latency",
        "SrcCrit → TgtCrit: high end-to-end latency",
        "admin.Healthy: target falling behind source",
    }

    crashed = by_title["admin.Crashed: application not running"]
    assert crashed.severity == Severity.CRITICAL
    assert crashed.evidence["status"] == "CRASH"
    assert crashed.evidence["problem_minutes"] == 20

    assert by_title["admin.Backpressured: sustained backpressure"].evidence["backpressured_minutes"] == 20

    stalled = by_title["admin.Stalled: output stalled while input keeps arriving"]
    assert stalled.evidence["stalled_minutes"] == 40
    assert stalled.evidence["input_delta"] == 2000

    assert by_title["admin.Healthy: checkpoints not advancing"].evidence["minutes_since_checkpoint"] == 90

    warn = by_title["SrcWarn → TgtWarn: high end-to-end latency"]
    assert (warn.severity, warn.entity_type, warn.evidence["app_name"]) == (
        Severity.WARNING, "pipeline", "admin.Backpressured"
    )
    assert warn.evidence["latest_lee_minutes"] == 10.0
    assert warn.evidence["window_max_lee_minutes"] == 15.0
    assert by_title["SrcCrit → TgtCrit: high end-to-end latency"].severity == Severity.CRITICAL

    divergence = by_title["admin.Healthy: target falling behind source"]
    assert divergence.evidence["pending_events"] == 5000  # AUDIT's -3000 didn't net it down
    assert divergence.evidence["pending_events_at_window_start"] == 500
    assert [t["source"] for t in divergence.evidence["top_tables"]] == ["SRC.ORDERS", "SRC.ITEMS"]

    # With no usable LLM response, every summary is the agent's own factual text.
    assert "CRASH" in crashed.summary


async def test_thresholds_are_tunable_per_deployment():
    findings = await _run(
        {"striim_mon_appdetail": APPDETAIL},
        terminated_threshold_minutes=30,  # admin.Crashed has only been down 20
        backpressure_threshold_minutes=30,
    )
    titles = {f.title for f in findings}
    assert "admin.Crashed: application not running" not in titles
    assert "admin.Backpressured: sustained backpressure" not in titles
    assert "admin.Stalled: output stalled while input keeps arriving" in titles


async def test_checks_whose_tables_are_missing_are_skipped():
    findings = await _run({"striim_mon_appdetail": APPDETAIL})  # no lee / checkpoint / comparison tables
    assert {f.entity_type for f in findings} == {"application"}
    assert not any("latency" in f.title or "checkpoint" in f.title for f in findings)


async def test_no_striimwatcher_tables_at_all_fails_loudly():
    schema = await seed({})
    try:
        ctx = AgentContext(data_source=adapter_for(schema), model_router=FakeModelRouter())
        with pytest.raises(NoApplicableChecksError, match="schema/dataset"):
            await ReplicationPipelineAgent().run(ctx)
    finally:
        await drop(schema)


async def test_reports_when_striimwatcher_itself_has_gone_quiet():
    stale_rows = [{**row, "batchdate": row["batchdate"] - timedelta(hours=3)} for row in APPDETAIL]
    findings = await _run({"striim_mon_appdetail": stale_rows})
    silence = [f for f in findings if f.entity_type == "striimwatcher"]
    assert len(silence) == 1
    assert silence[0].severity == Severity.CRITICAL
    assert silence[0].evidence["minutes_since"] >= 180
    # Windows anchor on the data's own latest poll, so the other checks still see the problems.
    assert any(f.title == "admin.Crashed: application not running" for f in findings)
