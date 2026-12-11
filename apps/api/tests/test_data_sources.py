from __future__ import annotations

import uuid

import asyncpg
import pytest
from appdb import get_settings
from httpx import AsyncClient
from sqlalchemy.engine import make_url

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
    assert result.json() == {
        "success": True,
        "detail": (
            "Connected, but schema 'public' has no StriimWatcher tables (striim_mon_*). "
            "StriimWatcher's PostgreSQL scripts create them in the mon schema."
        ),
        "striim_tables": 0,
    }

    tables = await client.get(f"/api/v1/data-sources/{data_source_id}/tables")
    assert tables.status_code == 200
    # `data_sources` itself is the table the test above just wrote into.
    assert "data_sources" in tables.json()["tables"]


def _real_postgres(schema: str, **overrides: object) -> dict:
    url = make_url(get_settings().database_url)
    config = {
        "host": url.host, "port": url.port or 5432, "database": url.database, "user": url.username, "schema": schema,
    }
    return {
        "name": f"pg-{schema}-{uuid.uuid4().hex[:6]}",
        "kind": "postgres",
        "config": {**config, **overrides},
        "credentials": url.password or "",
        "is_default": False,
    }


async def _test(client: AsyncClient, payload: dict) -> dict:
    create = await client.post("/api/v1/data-sources", json=payload)
    assert create.status_code == 201
    result = await client.post(f"/api/v1/data-sources/{create.json()['id']}/test")
    assert result.status_code == 200
    return result.json()


async def test_connection_counts_striimwatcher_tables(client: AsyncClient):
    url = make_url(get_settings().database_url)
    conn = await asyncpg.connect(
        host=url.host, port=url.port or 5432, user=url.username, password=url.password, database=url.database
    )
    try:
        await conn.execute("CREATE SCHEMA IF NOT EXISTS mon_ds_test")
        await conn.execute("CREATE TABLE IF NOT EXISTS mon_ds_test.striim_mon_appdetail (batchdate TIMESTAMP)")
        await conn.execute("CREATE TABLE IF NOT EXISTS mon_ds_test.striim_mon_lee (batchdate TIMESTAMP)")
        await conn.execute("CREATE TABLE IF NOT EXISTS mon_ds_test.something_else (id INT)")
        result = await _test(client, _real_postgres("mon_ds_test"))
    finally:
        await conn.execute("DROP SCHEMA mon_ds_test CASCADE")
        await conn.close()
    assert result == {
        "success": True,
        "detail": "Connected. Found 2 StriimWatcher tables in schema 'mon_ds_test'.",
        "striim_tables": 2,
    }


async def test_connection_failures_are_explained(client: AsyncClient):
    wrong_password = {**_real_postgres("public"), "credentials": "definitely-not-the-password"}
    result = await _test(client, wrong_password)
    assert result["success"] is False and result["striim_tables"] is None
    assert result["detail"].startswith("PostgreSQL rejected the password for user")

    result = await _test(client, _real_postgres("public", host="localhost", port=1))
    assert result["success"] is False
    assert "host.docker.internal" in result["detail"]

    result = await _test(client, _real_postgres("public", database="no_such_db"))
    assert result["detail"].startswith("There's no database named 'no_such_db'")


async def test_listing_tables_explains_failures(client: AsyncClient):
    create = await client.post("/api/v1/data-sources", json=_real_postgres("public", host="localhost", port=1))
    resp = await client.get(f"/api/v1/data-sources/{create.json()['id']}/tables")
    assert resp.status_code == 502 and "host.docker.internal" in resp.json()["detail"]


async def test_names_must_be_unique(client: AsyncClient):
    first = await client.post("/api/v1/data-sources", json=_POSTGRES_PAYLOAD)
    again = await client.post("/api/v1/data-sources", json=_POSTGRES_PAYLOAD)
    assert again.status_code == 409 and again.json()["detail"] == "A data source named 'test-postgres' already exists."

    other = await client.post("/api/v1/data-sources", json={**_POSTGRES_PAYLOAD, "name": "other"})
    rename = await client.patch(f"/api/v1/data-sources/{other.json()['id']}", json={"name": "test-postgres"})
    assert rename.status_code == 409
    keep = await client.patch(f"/api/v1/data-sources/{first.json()['id']}", json={"name": "test-postgres"})
    assert keep.status_code == 200


async def test_editing_keeps_the_stored_credentials_unless_replaced(client: AsyncClient):
    payload = _real_postgres("public")
    created = (await client.post("/api/v1/data-sources", json={**payload, "credentials": "wrong"})).json()
    path = f"/api/v1/data-sources/{created['id']}"

    assert (await client.post(f"{path}/test")).json()["success"] is False
    edited = await client.patch(path, json={"config": {**payload["config"], "schema": "mon"}})
    assert edited.status_code == 200 and edited.json()["config"]["schema"] == "mon"
    assert (await client.post(f"{path}/test")).json()["success"] is False  # still the wrong password

    await client.patch(path, json={"credentials": payload["credentials"]})
    assert (await client.post(f"{path}/test")).json()["success"] is True

    bad = await client.patch(path, json={"config": {**payload["config"], "port": "abc"}})
    assert bad.status_code == 422
