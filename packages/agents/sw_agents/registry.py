"""In-process registry of agent classes, keyed by ``BaseAgent.key``.

The five built-in agents (Resource Health, Replication Pipeline, Connector
Usage, Cross-Table Correlator, Log & Alert Triage) register themselves here
as they land — see ``sw_agents.builtin.register_builtin_agents``, called once
at API/worker startup. Re-registering the exact same class is a harmless
no-op (useful under ``--reload``); a different class claiming an
already-used key is a real conflict and raises.
"""

from __future__ import annotations

from sw_agents.base import BaseAgent

_REGISTRY: dict[str, type[BaseAgent]] = {}


def register(agent_cls: type[BaseAgent]) -> type[BaseAgent]:
    existing = _REGISTRY.get(agent_cls.key)
    if existing is not None and existing is not agent_cls:
        raise ValueError(
            f"agent key {agent_cls.key!r} is already registered to {existing.__qualname__}"
        )
    _REGISTRY[agent_cls.key] = agent_cls
    return agent_cls


def get_agent(key: str) -> type[BaseAgent]:
    return _REGISTRY[key]


def list_agents() -> list[type[BaseAgent]]:
    return list(_REGISTRY.values())
