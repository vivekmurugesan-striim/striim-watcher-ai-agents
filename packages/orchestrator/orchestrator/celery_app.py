"""Celery app shared by the ``worker`` and ``beat`` services.

The actual task bodies live in ``orchestrator.tasks`` (``run_agent``) and
``orchestrator.scheduler`` (``dispatch_due_agents``) — listed in ``include``
below so a worker/beat process started as ``celery -A
orchestrator.celery_app:celery_app`` picks up their ``@celery_app.task``
registrations, which importing this module alone wouldn't trigger.
"""

from __future__ import annotations

import asyncio
import os

from celery import Celery
from celery.signals import worker_ready

REDIS_URL = os.environ.get("REDIS_URL", "redis://redis:6379/0")

#: How often the dynamic dispatcher checks every enabled agent's own cron
#: expression (see ``orchestrator.scheduler``) — not how often any individual
#: agent runs.
DISPATCH_INTERVAL_SECONDS = 15.0

celery_app = Celery(
    "striim_watcher_agents",
    broker=REDIS_URL,
    backend=REDIS_URL,
    include=["orchestrator.tasks", "orchestrator.scheduler"],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    beat_schedule={
        "dispatch-due-agents": {
            "task": "orchestrator.dispatch_due_agents",
            "schedule": DISPATCH_INTERVAL_SECONDS,
        },
    },
)


@celery_app.task(name="orchestrator.ping")
def ping() -> str:
    return "pong"


@worker_ready.connect
def _sync_agents_on_worker_ready(**_kwargs: object) -> None:
    # The API's own startup does this too; also doing it here means a worker
    # started before (or without) the API still gets an up-to-date `agents`
    # table before `dispatch_due_agents` or `run_agent` ever reads from it.
    from orchestrator.registry_sync import sync_agents_from_registry

    asyncio.run(sync_agents_from_registry())
