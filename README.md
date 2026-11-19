# StriimWatcher Agent Platform

To run, orchestrate and monitor AI agents on top of Striim watcher data.

A modular, multi-agent system that mines [StriimWatcher](https://github.com/daniel-striim/StriimWatcher)
monitoring data (BigQuery or PostgreSQL) for resource, replication-pipeline and connector-health
patterns, explains findings in plain language, and surfaces them through its own UI.

The full design — architecture, data model, agent catalog, wireframes, and the phased
implementation plan this repo follows — lives in the design artifact produced before this code;
ask in the session that built this repo if you need it re-shared.

**Status:** Phase 0 — foundations. The stack builds and runs end to end (web ↔ api ↔
appdb/redis, Celery worker/beat wired to Redis), but no agents, data-source adapters, or model
routing are implemented yet. Every page in the UI says which phase fills it in.

## Quickstart

```bash
cp .env.example .env
docker compose up -d --build
```

- Web UI: http://localhost:8080
- API: http://localhost:8080/api/v1/healthz (proxied) or http://localhost:8000/api/v1/healthz (direct)

## Dev mode (hot reload)

```bash
cp .env.example .env
docker compose -f docker-compose.dev.yml up --build
```

- Web UI (Vite dev server): http://localhost:5173
- API (uvicorn --reload): http://localhost:8000

## Repository layout

```
apps/
  api/            FastAPI backend — REST + WS, SQLAlchemy app DB, Alembic migrations
  web/             React + Vite + TypeScript frontend (Tailwind)
packages/
  connectors/      Read-only warehouse adapters (BigQuery / PostgreSQL) + the guarded SQL tool
  modelrouter/      LiteLLM-based, provider-agnostic LLM access
  agents/          BaseAgent interface + registry; built-in agents land in Phase 3/4
  orchestrator/     Celery app (worker + beat) that runs agents on schedule
```

Each `packages/*` directory is an installable Python package (`pip install -e packages/<name>`),
installed editable inside the API/worker image — see `apps/api/Dockerfile`.

## Implementation phases

| Phase | Scope |
|---|---|
| P0 ✅ | Repo scaffold, Docker Compose, CI |
| P1 | BigQuery + PostgreSQL adapters, Data Sources settings UI |
| P2 | Agent core: registry, Celery Beat scheduling, model router, AI Providers settings UI |
| P3 | Resource Health, Replication Pipeline, Connector Usage agents + core UI screens |
| P4 | Cross-Table Correlator and Log & Alert Triage agents (LangGraph) |
| P5 | Budgets, audit log, auth, production Compose profile |

## Tests & linting

```bash
make test-api   # pytest, from a venv with apps/api[dev] installed
make lint-api   # ruff + mypy
make test-web   # tsc + vite build
make lint-web   # eslint
```

CI (`.github/workflows/ci.yml`) runs the same checks on every push/PR.
