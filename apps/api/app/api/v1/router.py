from fastapi import APIRouter

from app.api.v1.routes import data_sources, health

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(data_sources.router)

# Phase 2+ add here, each in its own routes/<name>.py:
#   ai_providers, agents, agent_runs, findings, pipelines, resources, connectors
