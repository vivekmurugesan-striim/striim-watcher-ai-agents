"""Runs the Connector Usage Agent's real SQL against seeded,
StriimWatcher-shaped PostgreSQL tables; only the LLM phrasing call is a
double (returning nothing parseable, so summaries are the agent's own)."""

from __future__ import annotations

import os
from typing import Any

import pytest

from sw_agents.base import AgentContext, Finding, Severity
from sw_agents.builtin.connector_usage import ConnectorUsageAgent
from tests.fakes import FakeModelRouter
from tests.warehouse import adapter_for, ago, drop, seed

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.skipif(not os.environ.get("PGHOST"), reason="set PGHOST (and PGPORT/...) to run these"),
]

POLLS = (0, 5, 10, 15, 20)


def _source(component: str, read_lag_ms_at: Any, freshness: int | None = 0) -> list[dict[str, Any]]:
    return [
        {
            "batchdate": ago(m),
            "appName": "admin.CDC",
            "componentName": component,
            "sourceRate": 100,
            "cpuRate": 0.4,
            "readLag": read_lag_ms_at(m),
            "sourceFreshnessMinutes": freshness,
        }
        for m in POLLS
    ]


SOURCES = [
    *_source("SrcLag", lambda m: 10 * 60_000 if m <= 10 else 1000),  # 10 min for 3 polls -> warning
    *_source("SrcVeryLag", lambda m: 40 * 60_000 if m <= 5 else 1000),  # 40 min for 2 polls -> critical
    *_source("SrcBlip", lambda m: 10 * 60_000 if m == 0 else 1000),  # one poll only -> nothing
    *_source("SrcStale", lambda m: 0, freshness=300),  # nothing read for 5 hours -> warning
]

TARGETS = [
    *[
        {"batchdate": ago(m), "appName": "admin.CDC", "componentName": "TgtDiscard", "targetRate": 50.0,
         "cpuRate": 0.2, "discardedEventCount": 25 if m == 0 else 10}
        for m in POLLS
    ],
    *[
        {"batchdate": ago(m), "appName": "admin.CDC", "componentName": "TgtSteady", "targetRate": 50.0,
         "cpuRate": 0.2, "discardedEventCount": 5}
        for m in POLLS
    ],
]

OJET_EXT = [
    {
        "batchdate": ago(m),
        "appname": "admin.CDC",
        "componentname": "OjetSrc",
        "logminerused": "900",  # 90% -> warning
        "logminermax": "1000",
        "captureused": "990 MB",  # 990 MB of 1 GB = 96.7% -> critical, units normalized
        "captureallocated": "1 GB",
        "applyused": "10",  # bare number vs sized limit: not comparable -> skipped
        "applyallocated": "100 MB",
        "streamsused": "10",
        "streamsallocated": "100",
    }
    for m in (0, 5, 10)
]

OJET = [
    {"batchdate": ago(m), "appname": "admin.CDC", "componentname": "OjetSrc", "txnspillingtodisk": m <= 10}
    for m in POLLS
]

OPEN_TRX = [
    # T1: open across the last 150 minutes, op count growing -> critical
    *[{"batchdate": ago(m), "appName": "admin.CDC", "componentName": "OjetSrc", "transactionId": "T1",
       "numOfOps": "500" if m == 0 else "100"} for m in range(0, 155, 5)],
    # T2: open for 40 minutes -> long-running too
    *[{"batchdate": ago(m), "appName": "admin.CDC", "componentName": "OjetSrc", "transactionId": "T2",
       "numOfOps": "7"} for m in range(0, 45, 5)],
    # T3: was open for a long time but committed 10 minutes ago -> ignored
    *[{"batchdate": ago(m), "appName": "admin.CDC", "componentName": "OjetSrc", "transactionId": "T3",
       "numOfOps": "9"} for m in range(10, 200, 5)],
]


async def _run(tables: dict[str, list[dict[str, Any]]], **params: Any) -> list[Finding]:
    schema = await seed(tables)
    try:
        ctx = AgentContext(data_source=adapter_for(schema), model_router=FakeModelRouter(response_text=""),
                           params=params)
        return await ConnectorUsageAgent().run(ctx)
    finally:
        await drop(schema)


async def test_detects_every_connector_problem_and_nothing_else():
    findings = await _run(
        {
            "striim_mon_source_information": SOURCES,
            "striim_mon_target_information": TARGETS,
            "striim_mon_ojet_ext_metrics": OJET_EXT,
            "striim_mon_ojet_metrics": OJET,
            "striim_mon_oracle_open_trx": OPEN_TRX,
        }
    )
    by_title = {f.title: f for f in findings}
    assert set(by_title) == {
        "SrcLag: source read lag",
        "SrcVeryLag: source read lag",
        "SrcStale: source not reading new data",
        "TgtDiscard: target discarding events",
        "OjetSrc: OJet LogMiner memory pressure",
        "OjetSrc: OJet Capture memory pressure",
        "OjetSrc: OJet transactions spilling to disk",
        "OjetSrc: long-running Oracle transactions",
    }

    assert by_title["SrcLag: source read lag"].severity == Severity.WARNING
    assert by_title["SrcLag: source read lag"].evidence["read_lag_minutes"] == 10.0
    assert by_title["SrcVeryLag: source read lag"].severity == Severity.CRITICAL

    discard = by_title["TgtDiscard: target discarding events"]
    assert (discard.entity_type, discard.evidence["new_discards"]) == ("target", 15)

    assert by_title["OjetSrc: OJet LogMiner memory pressure"].severity == Severity.WARNING
    capture = by_title["OjetSrc: OJet Capture memory pressure"]
    assert capture.severity == Severity.CRITICAL
    assert capture.evidence["usage_pct"] == pytest.approx(96.7, abs=0.1)

    trx = by_title["OjetSrc: long-running Oracle transactions"]
    assert trx.severity == Severity.CRITICAL
    assert trx.evidence["open_transaction_count"] == 2
    assert trx.evidence["oldest_transaction_id"] == "T1"
    assert trx.evidence["oldest_open_minutes"] == 150
    assert trx.evidence["transactions"][0]["ops"] == 500  # numOfOps changes were folded into one txn

    assert all(f.evidence["app_name"] == "admin.CDC" for f in findings)


async def test_non_oracle_deployment_skips_the_ojet_and_transaction_checks():
    findings = await _run({"striim_mon_source_information": SOURCES})
    assert {f.entity_name for f in findings} == {"SrcLag", "SrcVeryLag", "SrcStale"}
