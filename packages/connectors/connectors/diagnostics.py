"""Turns the errors BigQuery and PostgreSQL raise when a connection doesn't
work into messages an operator can act on.

The raw errors are accurate but rarely say what to do: Google's
``invalid_grant: account not found`` means the service account behind a key
was deleted; ``Connect call failed ('127.0.0.1', 5432)`` from inside the app's
container usually means the database runs on the host machine and should be
addressed as ``host.docker.internal``; a timeout to ``172.17.0.2`` usually
means a database container on another Docker network. Matching is by exception class name, so
this module imports neither driver (each is an optional extra).
"""

from __future__ import annotations

import ipaddress
import socket
from collections.abc import Mapping
from typing import Any

#: Hosts that mean "this container" when the app runs in Docker.
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "0.0.0.0"}

#: Where Docker puts container networks by default (172.17.x.x is the default
#: bridge; Compose networks take 172.18-172.31). Also a common LAN/VPC range, so
#: hints for it are phrased conditionally.
DOCKER_SUBNET = ipaddress.ip_network("172.16.0.0/12")

#: Prefix of every StriimWatcher monitoring table.
STRIIM_TABLE_PREFIX = "striim_mon_"


def count_striim_tables(tables: list[str]) -> int:
    """How many of ``tables`` (bare or ``dataset.table`` names) are StriimWatcher's."""
    return sum(1 for t in tables if t.rsplit(".", 1)[-1].lower().startswith(STRIIM_TABLE_PREFIX))


def _first_line(exc: BaseException) -> str:
    text = str(exc).strip()
    return text.splitlines()[0] if text else type(exc).__name__


def _is_docker_address(host: str) -> bool:
    try:
        return ipaddress.ip_address(host) in DOCKER_SUBNET
    except ValueError:
        return False


def _docker_network_hint(host: str) -> str:
    return (
        f" If {host} is another Docker container's address, the app can't reach it: Docker "
        "keeps containers on different networks apart. Attach that container to the app's "
        "network with docker network connect <app-folder>_default <container> (docker network ls "
        "lists it), then use the container's name as the host. Or use host.docker.internal with "
        "the port the container publishes."
    )


def _postgres(config: Mapping[str, Any], exc: BaseException) -> str | None:
    host = str(config.get("host", ""))
    port = config.get("port", 5432)
    where = f"{host}:{port}"
    name = type(exc).__name__

    if name == "InvalidPasswordError":
        return f"PostgreSQL rejected the password for user '{config.get('user', '')}'."
    if name == "InvalidCatalogNameError":
        return f"There's no database named '{config.get('database', '')}' on {where}."
    if name == "InvalidAuthorizationSpecificationError":
        return (
            f"{where} refused user '{config.get('user', '')}': {_first_line(exc)}. Check that the user "
            "exists and that the server's pg_hba.conf allows connections from the app."
        )
    if isinstance(exc, socket.gaierror):
        return f"Couldn't find a host named '{host}'. Check the spelling."
    if isinstance(exc, (ConnectionRefusedError, ConnectionResetError)) or (
        isinstance(exc, OSError) and "Connect call failed" in str(exc)
    ):
        if host.lower() in LOCAL_HOSTS:
            return (
                f"Nothing is accepting connections at {where} from inside the app's container, "
                "where localhost means the container itself. For a database on the machine "
                "running Docker, use host.docker.internal as the host."
            )
        if _is_docker_address(host):
            return f"Couldn't connect to {where}." + _docker_network_hint(host)
        return (
            f"{where} refused the connection. Check the host and port, and that the server "
            "accepts connections from this machine."
        )
    if isinstance(exc, TimeoutError):
        if _is_docker_address(host):
            return f"Timed out connecting to {where}." + _docker_network_hint(host)
        return (
            f"Timed out connecting to {where}. The server may be down, or a firewall may be "
            "blocking the app."
        )
    return None


def _bigquery(config: Mapping[str, Any], exc: BaseException) -> str | None:
    name = type(exc).__name__
    text = str(exc)
    if name == "RefreshError":
        if "account not found" in text:
            return (
                "Google doesn't recognize the service account in this key: it has probably been "
                "deleted or disabled. Create a new key (IAM & Admin → Service accounts) and paste "
                "it with Edit."
            )
        if "invalid_grant" in text:
            return (
                "Google rejected the service-account key (invalid_grant): it may have been revoked "
                "or deleted. Create a new key and paste it with Edit."
            )
        return f"Google couldn't sign in with this key: {_first_line(exc)}"
    if name == "Forbidden":
        return (
            "The service account isn't allowed to read this dataset. Give it BigQuery Data "
            "Viewer on the dataset and BigQuery Job User on the project."
        )
    if name == "NotFound":
        return (
            f"Dataset '{config.get('dataset', '')}' wasn't found in project "
            f"'{config.get('project_id', '')}'. Check both names."
        )
    if name == "JSONDecodeError":
        return "The stored service-account key isn't valid JSON. Paste the key file's contents again with Edit."
    return None


def describe_connection_error(dialect: str, config: Mapping[str, Any], exc: BaseException) -> str | None:
    """A plain-language explanation of ``exc`` for a ``dialect`` ("postgres" or
    "bigquery") data source, or None when it isn't a recognized connection
    problem (callers then show the original error)."""
    if dialect == "postgres":
        return _postgres(config, exc)
    if dialect == "bigquery":
        return _bigquery(config, exc)
    return None


def explain(dialect: str, config: Mapping[str, Any], exc: BaseException) -> str:
    """:func:`describe_connection_error`, falling back to the error's type and first line."""
    return describe_connection_error(dialect, config, exc) or f"{type(exc).__name__}: {_first_line(exc)}"
