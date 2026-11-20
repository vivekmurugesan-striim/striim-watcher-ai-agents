from fastapi import APIRouter

from app.api.v1.routes import agent_runs, agents, ai_providers, data_sources, findings, health

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(data_sources.router)
api_router.include_router(ai_providers.router)
api_router.include_router(agents.router)
api_router.include_router(agent_runs.router)
api_router.include_router(findings.router)

# Phase 3+ add here, each in its own routes/<name>.py:
#   pipelines, resources, connectors
