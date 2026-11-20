from fastapi import APIRouter

from app.api.v1.routes import ai_providers, data_sources, health

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(data_sources.router)
api_router.include_router(ai_providers.router)

# Phase 2+ add here, each in its own routes/<name>.py:
#   agents, agent_runs, findings, pipelines, resources, connectors
