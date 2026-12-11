from __future__ import annotations

import json
import socket

from connectors.diagnostics import count_striim_tables, describe_connection_error, explain

PG = {"host": "db.example.com", "port": 5433, "database": "watch", "user": "reader", "schema": "mon"}
BQ = {"project_id": "my-project-123", "dataset": "striim_watcher"}


def _named(name: str, message: str = "") -> Exception:
    """An exception whose class has the driver's name, without importing the driver."""
    return type(name, (Exception,), {})(message)


def test_counts_only_striimwatcher_tables():
    assert count_striim_tables(["ds.striim_mon_lee", "STRIIM_MON_APPDETAIL", "data_sources", "mon_other"]) == 2


def test_postgres_errors():
    assert describe_connection_error("postgres", PG, _named("InvalidPasswordError")) == (
        "PostgreSQL rejected the password for user 'reader'."
    )
    assert describe_connection_error("postgres", PG, _named("InvalidCatalogNameError")) == (
        "There's no database named 'watch' on db.example.com:5433."
    )
    assert "pg_hba.conf" in describe_connection_error(
        "postgres", PG, _named("InvalidAuthorizationSpecificationError", "no pg_hba.conf entry for host")
    )
    assert describe_connection_error("postgres", PG, socket.gaierror(8, "nodename nor servname")) == (
        "Couldn't find a host named 'db.example.com'. Check the spelling."
    )
    refused = OSError(61, "Connect call failed ('10.0.0.5', 5433)")
    assert describe_connection_error("postgres", PG, refused).startswith("db.example.com:5433 refused the connection")
    assert describe_connection_error("postgres", PG, TimeoutError()).startswith("Timed out connecting")


def test_localhost_points_at_host_docker_internal():
    for host in ("localhost", "127.0.0.1"):
        message = describe_connection_error("postgres", {**PG, "host": host}, ConnectionRefusedError())
        assert "host.docker.internal" in message and "the container itself" in message


def test_docker_addresses_get_a_network_hint():
    docker = {**PG, "host": "172.17.0.2"}
    for exc in (TimeoutError(), ConnectionRefusedError()):
        message = describe_connection_error("postgres", docker, exc)
        assert message is not None
        assert "If 172.17.0.2 is another Docker container's address" in message
        assert "docker network connect" in message
    # Ordinary hosts and addresses outside Docker's range keep the plain message.
    for host in ("db.example.com", "10.0.0.5", "192.168.1.20"):
        message = describe_connection_error("postgres", {**PG, "host": host}, TimeoutError())
        assert message is not None and "docker network" not in message


def test_bigquery_errors():
    gone = _named("RefreshError", "('invalid_grant: Invalid grant: account not found', {...})")
    assert "deleted or disabled" in describe_connection_error("bigquery", BQ, gone)
    revoked = _named("RefreshError", "('invalid_grant: Invalid JWT Signature.', {...})")
    assert "revoked" in describe_connection_error("bigquery", BQ, revoked)
    assert "Data Viewer" in describe_connection_error("bigquery", BQ, _named("Forbidden", "403 Access Denied"))
    assert describe_connection_error("bigquery", BQ, _named("NotFound", "404 Not found: Dataset")) == (
        "Dataset 'striim_watcher' wasn't found in project 'my-project-123'. Check both names."
    )
    try:
        json.loads("not json")
    except json.JSONDecodeError as exc:
        assert "isn't valid JSON" in describe_connection_error("bigquery", BQ, exc)


def test_unrecognized_errors_fall_back_to_the_first_line():
    error = ValueError("something odd\n  with a long traceback")
    assert describe_connection_error("postgres", PG, error) is None
    assert explain("postgres", PG, error) == "ValueError: something odd"
    assert explain("bigquery", BQ, RuntimeError()) == "RuntimeError: RuntimeError"


def test_messages_never_include_the_credentials():
    config = {**PG, "credentials": "s3cret"}
    for exc in (_named("InvalidPasswordError"), ConnectionRefusedError(), TimeoutError(), _named("InvalidCatalogNameError")):
        assert "s3cret" not in explain("postgres", config, exc)
