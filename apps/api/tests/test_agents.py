from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from appdb import async_session_maker
from appdb.models import Agent
from httpx import AsyncClient

from app.api.v1.routes import agents as agents_route

pytestmark = pytest.mark.asyncio


@pytest.fixture
def no_broker(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """POST /agents/{key}/run calls run_agent_task.delay(...) — stub it so
    these tests need no real Celery broker."""
    calls: list[str] = []
    monkeypatch.setattr(agents_route.run_agent_task, "delay", lambda run_id, *_args: calls.append(run_id))
    return calls


async def test_list_agents_includes_the_registered_test_agent(client: AsyncClient):
    resp = await client.get("/api/v1/agents")
    assert resp.status_code == 200
    by_key = {a["key"]: a for a in resp.json()}
    assert "api-test-agent" in by_key
    assert by_key["api-test-agent"]["is_registered"] is True
    assert by_key["api-test-agent"]["enabled"] is True
    assert by_key["api-test-agent"]["description"] == "Files one info finding."
    assert by_key["api-test-agent"]["how_it_works"] == ["Returns a fixed finding."]
    assert by_key["api-test-agent"]["parameters"] == [
        {"name": "threshold", "default": 5, "description": "Unused."}
    ]


async def test_get_unknown_agent_is_404(client: AsyncClient):
    resp = await client.get("/api/v1/agents/does-not-exist")
    assert resp.status_code == 404


async def test_update_schedule_and_enabled(client: AsyncClient):
    resp = await client.patch(
        "/api/v1/agents/api-test-agent", json={"enabled": False, "schedule_cron": "0 * * * *"}
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["enabled"] is False
    assert body["schedule_cron"] == "0 * * * *"


async def test_next_run_follows_the_schedule_and_stops_when_disabled(client: AsyncClient):
    resp = await client.patch("/api/v1/agents/api-test-agent", json={"schedule_cron": "0 6 * * *"})
    next_run = datetime.fromisoformat(resp.json()["next_run_at"])
    now = datetime.now(UTC)
    assert (next_run.hour, next_run.minute, next_run.utcoffset()) == (6, 0, timedelta(0))
    assert now < next_run <= now + timedelta(days=1)

    resp = await client.patch("/api/v1/agents/api-test-agent", json={"enabled": False})
    assert resp.json()["next_run_at"] is None


async def test_update_rejects_an_invalid_cron_expression(client: AsyncClient):
    resp = await client.patch("/api/v1/agents/api-test-agent", json={"schedule_cron": "not a cron"})
    assert resp.status_code == 422


async def test_update_rejects_an_unknown_data_source(client: AsyncClient):
    resp = await client.patch("/api/v1/agents/api-test-agent", json={"data_source_id": "x" * 36})
    assert resp.status_code == 422


async def test_run_now_queues_a_run_and_returns_it(client: AsyncClient, no_broker: list[str]):
    resp = await client.post("/api/v1/agents/api-test-agent/run")
    assert resp.status_code == 202
    body = resp.json()
    assert body["status"] == "running"
    assert len(no_broker) == 1
    assert no_broker[0] == body["id"]

    runs = await client.get("/api/v1/agent-runs?agent_key=api-test-agent")
    assert runs.status_code == 200
    assert [r["id"] for r in runs.json()] == [body["id"]]


async def test_run_now_is_404_for_a_key_with_no_db_row(client: AsyncClient):
    resp = await client.post("/api/v1/agents/does-not-exist/run")
    assert resp.status_code == 404


async def test_run_now_refuses_a_db_row_whose_code_was_removed(client: AsyncClient):
    # A row can outlive its code (run history must survive an agent being
    # removed) — but there's nothing to actually execute for it anymore.
    async with async_session_maker() as session:
        session.add(
            Agent(key="removed-agent", name="Removed", category="test", schedule_cron="*/5 * * * *")
        )
        await session.commit()

    resp = await client.post("/api/v1/agents/removed-agent/run")
    assert resp.status_code == 409
    detail = (await client.get("/api/v1/agents/removed-agent")).json()
    assert (detail["is_registered"], detail["description"], detail["parameters"]) == (False, "", [])
