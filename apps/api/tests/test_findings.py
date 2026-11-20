from __future__ import annotations

import uuid

import pytest
from appdb import async_session_maker
from appdb.models import Agent, AgentRun, Finding
from httpx import AsyncClient

pytestmark = pytest.mark.asyncio


async def _seed_finding(severity: str = "warning", status: str = "new") -> str:
    async with async_session_maker() as session:
        key = f"findings-test-agent-{uuid.uuid4().hex[:8]}"
        agent = Agent(key=key, name="x", category="test", schedule_cron="*/5 * * * *")
        session.add(agent)
        await session.flush()
        run = AgentRun(agent_id=agent.id, status="success")
        session.add(run)
        await session.flush()
        finding = Finding(
            agent_run_id=run.id,
            severity=severity,
            entity_type="application",
            entity_name="admin.Demo",
            title="demo finding",
            summary="something worth a look",
            evidence={"sql": "SELECT 1"},
            status=status,
        )
        session.add(finding)
        await session.commit()
        await session.refresh(finding)
        return finding.id


async def test_list_findings(client: AsyncClient):
    await _seed_finding(severity="critical")
    resp = await client.get("/api/v1/findings")
    assert resp.status_code == 200
    body = resp.json()
    assert len(body) == 1
    assert body[0]["severity"] == "critical"
    assert body[0]["status"] == "new"


async def test_filter_by_severity_and_status(client: AsyncClient):
    await _seed_finding(severity="critical", status="new")
    await _seed_finding(severity="info", status="resolved")

    resp = await client.get("/api/v1/findings?severity=critical")
    assert [f["severity"] for f in resp.json()] == ["critical"]

    resp = await client.get("/api/v1/findings?status=resolved")
    assert [f["status"] for f in resp.json()] == ["resolved"]


async def test_update_status(client: AsyncClient):
    finding_id = await _seed_finding()
    resp = await client.patch(f"/api/v1/findings/{finding_id}", json={"status": "ack"})
    assert resp.status_code == 200
    assert resp.json()["status"] == "ack"


async def test_update_rejects_an_invalid_status(client: AsyncClient):
    finding_id = await _seed_finding()
    resp = await client.patch(f"/api/v1/findings/{finding_id}", json={"status": "not-a-real-status"})
    assert resp.status_code == 422


async def test_unknown_finding_is_404(client: AsyncClient):
    resp = await client.patch(f"/api/v1/findings/{'x' * 36}", json={"status": "ack"})
    assert resp.status_code == 404
