from __future__ import annotations

import uuid

import pytest
from appdb import async_session_maker
from appdb.models import Agent, AgentRun, Finding
from httpx import AsyncClient

pytestmark = pytest.mark.asyncio


async def _seed_finding(
    severity: str = "warning", status: str = "new", entity_type: str = "application", kind: str = "alert"
) -> str:
    async with async_session_maker() as session:
        key = f"findings-test-agent-{uuid.uuid4().hex[:8]}"
        agent = Agent(key=key, name="x", category="test", schedule_cron="*/5 * * * *")
        session.add(agent)
        await session.flush()
        run = AgentRun(agent_id=agent.id, status="success")
        session.add(run)
        await session.flush()
        finding = Finding(
            agent_id=agent.id,
            agent_run_id=run.id,
            severity=severity,
            entity_type=entity_type,
            entity_name="admin.Demo",
            title="demo finding",
            summary="something worth a look",
            evidence={"sql": "SELECT 1"},
            status=status,
            kind=kind,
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


async def test_filter_by_entity_types_and_multiple_statuses(client: AsyncClient):
    await _seed_finding(entity_type="node")
    await _seed_finding(entity_type="cluster", status="ack")
    await _seed_finding(entity_type="application")
    await _seed_finding(entity_type="node", status="resolved")

    resp = await client.get("/api/v1/findings?entity_type=node&entity_type=cluster&status=new&status=ack")
    assert sorted(f["entity_type"] for f in resp.json()) == ["cluster", "node"]


async def test_summary_counts_only_open_findings(client: AsyncClient):
    await _seed_finding(severity="critical", entity_type="application")
    await _seed_finding(severity="warning", entity_type="node", status="ack")
    await _seed_finding(severity="critical", entity_type="application", status="resolved")

    agent_of = {f["severity"] + f["status"]: f["agent_id"] for f in (await client.get("/api/v1/findings")).json()}

    resp = await client.get("/api/v1/findings/summary")
    assert resp.status_code == 200
    assert resp.json() == {
        "open_by_severity": {"critical": 1, "warning": 1, "info": 0},
        "open_by_entity_type": {"application": 1, "node": 1},
        "open_by_kind": {"alert": 2, "insight": 0},
        # Each seeded finding has its own agent; the resolved one's agent is absent.
        "open_by_agent": {
            agent_of["criticalnew"]: {"critical": 1, "warning": 0, "info": 0},
            agent_of["warningack"]: {"critical": 0, "warning": 1, "info": 0},
        },
    }


async def test_filter_by_agent(client: AsyncClient):
    await _seed_finding(severity="critical")
    await _seed_finding(severity="info")
    agent_id = next(f["agent_id"] for f in (await client.get("/api/v1/findings")).json() if f["severity"] == "info")
    resp = await client.get(f"/api/v1/findings?agent_id={agent_id}")
    assert [f["severity"] for f in resp.json()] == ["info"]


async def test_filter_by_kind(client: AsyncClient):
    await _seed_finding(kind="alert")
    await _seed_finding(kind="insight")
    resp = await client.get("/api/v1/findings?kind=insight")
    assert [f["kind"] for f in resp.json()] == ["insight"]
    assert (await client.get("/api/v1/findings?kind=bogus")).status_code == 422


@pytest.fixture
def queued(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Stubs the Celery dispatch so asking needs no broker."""
    from app.api.v1.routes import findings as findings_route

    calls: list[str] = []
    monkeypatch.setattr(findings_route.answer_question_task, "delay", lambda qid: calls.append(qid))
    return calls


async def test_asking_a_follow_up_queues_it_and_lists_it(client: AsyncClient, queued: list[str]):
    finding_id = await _seed_finding()
    resp = await client.post(
        f"/api/v1/findings/{finding_id}/questions", json={"question": "  Has this happened before?  "}
    )
    assert resp.status_code == 202, resp.text
    body = resp.json()
    assert (body["status"], body["question"], body["answer"]) == ("pending", "Has this happened before?", None)
    assert queued == [body["id"]]

    listed = (await client.get(f"/api/v1/findings/{finding_id}/questions")).json()
    assert [q["id"] for q in listed] == [body["id"]]


async def test_follow_up_validation(client: AsyncClient, queued: list[str]):
    finding_id = await _seed_finding()
    assert (await client.post(f"/api/v1/findings/{finding_id}/questions", json={"question": ""})).status_code == 422
    too_long = {"question": "x" * 1001}
    assert (await client.post(f"/api/v1/findings/{finding_id}/questions", json=too_long)).status_code == 422
    missing = f"/api/v1/findings/{'x' * 36}/questions"
    assert (await client.post(missing, json={"question": "why?"})).status_code == 404
    assert (await client.get(missing)).status_code == 404
    assert queued == []


async def test_a_question_that_cannot_be_queued_is_marked_failed(client: AsyncClient, monkeypatch: pytest.MonkeyPatch):
    from app.api.v1.routes import findings as findings_route

    def broker_down(_qid: str) -> None:
        raise ConnectionError("redis unavailable")

    monkeypatch.setattr(findings_route.answer_question_task, "delay", broker_down)
    finding_id = await _seed_finding()
    resp = await client.post(f"/api/v1/findings/{finding_id}/questions", json={"question": "why?"})
    assert resp.status_code == 202
    assert resp.json()["status"] == "error" and "couldn't queue" in resp.json()["error"]
