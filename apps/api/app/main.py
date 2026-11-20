from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from appdb import assert_secret_key_is_safe, get_settings
from connectors.builtin import register_builtin_adapters
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from orchestrator.registry_sync import sync_agents_from_registry
from sw_agents.builtin import register_builtin_agents

from app.api.v1.router import api_router

settings = get_settings()


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    # Fails fast at startup rather than on the first request that happens to
    # touch a secret — same check `encrypt_secret`/`decrypt_secret` run lazily,
    # called here too so a misconfigured deployment never gets as far as
    # accepting traffic.
    assert_secret_key_is_safe()
    register_builtin_adapters()
    register_builtin_agents()
    await sync_agents_from_registry()
    yield


app = FastAPI(
    title="StriimWatcher Agent Platform API",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_allow_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router, prefix="/api/v1")
