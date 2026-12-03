"""Registers the built-in, shipped agents. Call once at process startup (the
API's lifespan and the Celery worker's ``worker_ready`` signal both do this)
rather than at import time, so merely importing ``sw_agents`` never has the
side effect of registering anything.
"""

from __future__ import annotations

from sw_agents.registry import register


def register_builtin_agents() -> None:
    from sw_agents.builtin.connector_usage import ConnectorUsageAgent
    from sw_agents.builtin.correlator import CrossTableCorrelatorAgent
    from sw_agents.builtin.log_triage import LogTriageAgent
    from sw_agents.builtin.replication_pipeline import ReplicationPipelineAgent
    from sw_agents.builtin.resource_health import ResourceHealthAgent

    register(ResourceHealthAgent)
    register(ReplicationPipelineAgent)
    register(ConnectorUsageAgent)
    register(CrossTableCorrelatorAgent)
    register(LogTriageAgent)
