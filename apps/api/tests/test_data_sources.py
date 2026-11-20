from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy.engine import make_url

from app.core.config import get_settings

pytestmark = pytest.mark.asyncio

_POSTGRES_PAYLOAD = {
    "name": "test-postgres",
    "kind": "postgres",
    "config": {"host": "x", "port": 5432, "database": "x", "user": "x", "schema": "mon"},
    "credentials": "x",
    "is_default": True,
}


async def test_create_read_update_delete(client: AsyncClient):
    resp = await client.post("/api/v1/data-sources", json=_POSTGRES_PAYLOAD)
    assert resp.status_code == 201
    body = resp.json()
    assert body["name"] == "test-postgres"
    assert body["is_default"] is True
    assert "credentials" not in body
    assert "credentials_encrypted" not in body
    data_source_id = body["id"]

    resp = await client.get("/api/v1/data-sources")
    assert resp.status_code == 200
    assert [d["id"] for d in resp.json()] == [data_source_id]

    resp = await client.patch(f"/api/v1/data-sources/{data_source_id}", json={"name": "renamed"})
    assert resp.status_code == 200
    assert resp.json()["name"] == "renamed"

    resp = await client.delete(f"/api/v1/data-sources/{data_source_id}")
    assert resp.status_code == 204

    resp = await client.get(f"/api/v1/data-sources/{data_source_id}")
    assert resp.status_code == 404


async def test_only_one_default_at_a_time(client: AsyncClient):
    first = {**_POSTGRES_PAYLOAD, "name": "a"}
    second = {**_POSTGRES_PAYLOAD, "name": "b"}
    await client.post("/api/v1/data-sources", json=first)
    await client.post("/api/v1/data-sources", json=second)

    listing = (await client.get("/api/v1/data-sources")).json()
    defaults = [d["name"] for d in listing if d["is_default"]]
    assert defaults == ["b"]


async def test_unknown_data_source_is_404(client: AsyncClient):
    resp = await client.post(f"/api/v1/data-sources/{'x' * 36}/test")
    assert resp.status_code == 404


async def test_connection_against_the_real_app_db(client: AsyncClient):
    """Exercises the full path (API -> decrypt -> PostgresAdapter -> a real
    network connection) by pointing a data source at the same Postgres server
    these tests already run against — standing in for a separate warehouse,
    since no actual StriimWatcher warehouse is available in CI."""
    url = make_url(get_settings().database_url)
    payload = {
        "name": "real-postgres",
        "kind": "postgres",
        "config": {
            "host": url.host,
            "port": url.port or 5432,
            "database": url.database,
            "user": url.username,
            "schema": "public",
        },
        "credentials": url.password or "",
        "is_default": False,
    }
    create = await client.post("/api/v1/data-sources", json=payload)
    assert create.status_code == 201
    data_source_id = create.json()["id"]

    result = await client.post(f"/api/v1/data-sources/{data_source_id}/test")
    assert result.status_code == 200
    assert result.json() == {"success": True, "detail": "connection OK"}

    tables = await client.get(f"/api/v1/data-sources/{data_source_id}/tables")
    assert tables.status_code == 200
    # `data_sources` itself is the table the test above just wrote into.
    assert "data_sources" in tables.json()["tables"]
