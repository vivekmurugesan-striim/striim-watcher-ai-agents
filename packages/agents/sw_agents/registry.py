"""In-process registry of agent classes, keyed by ``BaseAgent.key``.

Empty at Phase 0 — the five built-in agents (Resource Health, Replication
Pipeline, Connector Usage, Cross-Table Correlator, Log & Alert Triage) register
themselves here as they're implemented in Phase 3/4, e.g.::

    from sw_agents import register
    from sw_agents.builtin.resource_health import ResourceHealthAgent

    register(ResourceHealthAgent)
"""

from __future__ import annotations

from sw_agents.base import BaseAgent

_REGISTRY: dict[str, type[BaseAgent]] = {}


def register(agent_cls: type[BaseAgent]) -> type[BaseAgent]:
    if agent_cls.key in _REGISTRY:
        raise ValueError(f"agent key {agent_cls.key!r} is already registered")
    _REGISTRY[agent_cls.key] = agent_cls
    return agent_cls


def get_agent(key: str) -> type[BaseAgent]:
    return _REGISTRY[key]


def list_agents() -> list[type[BaseAgent]]:
    return list(_REGISTRY.values())
