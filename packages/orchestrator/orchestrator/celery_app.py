"""Celery app shared by the ``worker`` and ``beat`` services.

Phase 0 wires up the broker/backend and a liveness task so the Docker Compose
stack can prove worker ↔ redis ↔ beat connectivity end to end. ``beat_schedule``
is intentionally empty here — Phase 2 replaces it with a ``DatabaseScheduler``
(or an equivalent periodic loader) that reads ``agents.schedule_cron`` from the
app DB, so schedules are editable from Settings without redeploying.
"""

from __future__ import annotations

import os

from celery import Celery

REDIS_URL = os.environ.get("REDIS_URL", "redis://redis:6379/0")

celery_app = Celery(
    "striim_watcher_agents",
    broker=REDIS_URL,
    backend=REDIS_URL,
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    beat_schedule={},  # populated from the `agents` table starting Phase 2
)


@celery_app.task(name="orchestrator.ping")
def ping() -> str:
    return "pong"


@celery_app.task(name="orchestrator.run_agent")
def run_agent(agent_key: str, data_source_id: str) -> None:
    """Entry point Celery Beat (or an on-demand API call) invokes per agent run.

    Stubbed in Phase 0 — Phase 2 wires this to ``sw_agents.get_agent``, builds an
    ``AgentContext`` from the given data source + the agent's configured model
    provider, runs it, and persists an ``agent_runs`` row plus any ``findings``.
    """
    raise NotImplementedError("agent execution lands in Phase 2 — see sw_agents.registry")
