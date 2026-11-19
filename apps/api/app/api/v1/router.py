from fastapi import APIRouter

from app.api.v1.routes import health

api_router = APIRouter()
api_router.include_router(health.router)

# Phase 1+ add here, each in its own routes/<name>.py:
#   data_sources, ai_providers, agents, agent_runs, findings, pipelines, resources, connectors
