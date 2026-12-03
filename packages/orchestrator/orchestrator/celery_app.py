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
from collections.abc import Coroutine
from typing import Any

from celery import Celery
from celery.signals import worker_ready

REDIS_URL = os.environ.get("REDIS_URL", "redis://redis:6379/0")

#: How often the dynamic dispatcher checks every enabled agent's own cron
#: expression (see ``orchestrator.scheduler``) — not how often any individual
#: agent runs.
DISPATCH_INTERVAL_SECONDS = 15.0

#: Hard ceiling on one agent run. A run that hits it is killed by Celery
#: without writing a result, so ``STALE_RUN_MINUTES`` must stay above it.
RUN_TIME_LIMIT_SECONDS = 20 * 60

#: A run still marked "running" this long after it started has been
#: abandoned — the worker died, restarted or was killed by the time limit
#: mid-run — and the dispatcher marks it failed so it doesn't sit there
#: forever.
STALE_RUN_MINUTES = 30

celery_app = Celery(
    "striim_watcher_agents",
    broker=REDIS_URL,
    backend=REDIS_URL,
    include=["orchestrator.tasks", "orchestrator.chat_tasks", "orchestrator.scheduler"],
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


def run_async[T](coro: Coroutine[Any, Any, T]) -> T:
    """Runs a task body in a fresh event loop, then empties the app DB
    connection pool before that loop closes. asyncpg connections are bound to
    the loop that opened them, so a pooled one handed to the *next* task's
    loop (or inherited by a forked pool worker) fails with "attached to a
    different loop"."""
    from appdb import engine

    async def with_pool_cleanup() -> T:
        try:
            return await coro
        finally:
            await engine.dispose()

    return asyncio.run(with_pool_cleanup())


@celery_app.task(name="orchestrator.ping")
def ping() -> str:
    return "pong"


@worker_ready.connect
def _sync_agents_on_worker_ready(**_kwargs: object) -> None:
    # The API's own startup does this too; also doing it here means a worker
    # started before (or without) the API still gets an up-to-date `agents`
    # table before `dispatch_due_agents` or `run_agent` ever reads from it.
    from orchestrator.registry_sync import sync_agents_from_registry

    run_async(sync_agents_from_registry())
