from __future__ import annotations

import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.asyncio

_PAYLOAD = {
    "name": "test-anthropic",
    "kind": "anthropic",
    "default_model": "claude-sonnet-5-5",
    "api_key": "sk-ant-abcdefgh12345678",
    "is_default": True,
}


async def test_create_never_returns_the_raw_key(client: AsyncClient):
    resp = await client.post("/api/v1/ai-providers", json=_PAYLOAD)
    assert resp.status_code == 201
    body = resp.json()
    assert body["name"] == "test-anthropic"
    assert body["is_default"] is True
    assert "api_key" not in body
    assert "api_key_encrypted" not in body
    assert body["api_key_masked"].endswith("5678")
    assert body["api_key_masked"] != _PAYLOAD["api_key"]


async def test_read_update_delete(client: AsyncClient):
    create = await client.post("/api/v1/ai-providers", json=_PAYLOAD)
    provider_id = create.json()["id"]

    resp = await client.get(f"/api/v1/ai-providers/{provider_id}")
    assert resp.status_code == 200
    assert resp.json()["default_model"] == "claude-sonnet-5-5"

    resp = await client.patch(f"/api/v1/ai-providers/{provider_id}", json={"default_model": "claude-opus-5-5"})
    assert resp.status_code == 200
    assert resp.json()["default_model"] == "claude-opus-5-5"
    # Rotating only default_model keeps the previously-saved key masked the same way.
    assert resp.json()["api_key_masked"].endswith("5678")

    resp = await client.delete(f"/api/v1/ai-providers/{provider_id}")
    assert resp.status_code == 204

    resp = await client.get(f"/api/v1/ai-providers/{provider_id}")
    assert resp.status_code == 404


async def test_provider_with_no_key_reports_none(client: AsyncClient):
    payload = {**_PAYLOAD, "name": "local-ollama", "kind": "ollama", "api_key": None, "is_default": False}
    resp = await client.post("/api/v1/ai-providers", json=payload)
    assert resp.status_code == 201
    assert resp.json()["api_key_masked"] is None


async def test_rotating_the_key_changes_the_masked_suffix(client: AsyncClient):
    create = await client.post("/api/v1/ai-providers", json=_PAYLOAD)
    provider_id = create.json()["id"]

    resp = await client.patch(f"/api/v1/ai-providers/{provider_id}", json={"api_key": "sk-ant-newkey0099"})
    assert resp.status_code == 200
    assert resp.json()["api_key_masked"].endswith("0099")


async def test_only_one_default_at_a_time(client: AsyncClient):
    first = {**_PAYLOAD, "name": "a"}
    second = {**_PAYLOAD, "name": "b"}
    await client.post("/api/v1/ai-providers", json=first)
    await client.post("/api/v1/ai-providers", json=second)

    listing = (await client.get("/api/v1/ai-providers")).json()
    defaults = [p["name"] for p in listing if p["is_default"]]
    assert defaults == ["b"]
