from fastapi import APIRouter

from app.api.v1.routes import (
    agent_runs,
    agents,
    ai_providers,
    chat,
    connectors,
    data_sources,
    findings,
    health,
    pipelines,
    resources,
)

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(data_sources.router)
api_router.include_router(ai_providers.router)
api_router.include_router(agents.router)
api_router.include_router(agent_runs.router)
api_router.include_router(findings.router)
api_router.include_router(pipelines.router)
api_router.include_router(connectors.router)
api_router.include_router(resources.router)
api_router.include_router(chat.router)
