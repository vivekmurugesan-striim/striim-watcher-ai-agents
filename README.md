# StriimWatcher Agent Platform

To run, orchestrate and monitor AI agents on top of Striim watcher data.

A modular, multi-agent system that mines [StriimWatcher](https://github.com/daniel-striim/StriimWatcher)
monitoring data (BigQuery or PostgreSQL) for resource, replication-pipeline and connector-health
patterns, explains findings in plain language, and surfaces them through its own UI.

The full design — architecture, data model, agent catalog, wireframes, and the phased
implementation plan this repo follows — lives in the design artifact produced before this code;
ask in the session that built this repo if you need it re-shared.

**Status:** Phase 2 — agent core. The Agents, AI Providers, and Findings machinery all work end
to end — schedule/enable an agent, run it on demand, Celery Beat dispatches due agents off their
own cron expression, results land as `agent_runs`/`findings` rows — but the `agents` table is
empty until Phase 3 ships the first real one. Settings → Data sources and AI providers add, test,
and delete real BigQuery/PostgreSQL connections and LLM provider keys, both encrypted at rest.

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
  appdb/           Settings, secret encryption, and SQLAlchemy models for the app's own
                    database — shared by the API and the orchestrator, never the
                    StriimWatcher warehouse itself (that's `connectors`, below)
  connectors/      Read-only warehouse adapters (BigQuery / PostgreSQL) + the guarded SQL tool
  modelrouter/      LiteLLM-based, provider-agnostic LLM access
  agents/          BaseAgent interface + registry; built-in agents land in Phase 3/4
  orchestrator/     Celery app (worker + beat): syncs the agent registry into the `agents`
                    table, dispatches whichever agents are due against their own cron
                    expression, and runs them — persisting `agent_runs` + `findings`
```

Each `packages/*` directory is an installable Python package (`pip install -e packages/<name>`),
installed editable inside the API/worker image — see `apps/api/Dockerfile`.

## Implementation phases

| Phase | Scope |
|---|---|
| P0 ✅ | Repo scaffold, Docker Compose, CI |
| P1 ✅ | BigQuery + PostgreSQL adapters, Data Sources settings UI |
| P2 ✅ | Agent core: registry sync, Celery Beat dynamic scheduling, model router, AI Providers + Agents UI |
| P3 | Resource Health, Replication Pipeline, Connector Usage agents + core UI screens |
| P4 | Cross-Table Correlator and Log & Alert Triage agents (LangGraph) |
| P5 | Budgets, audit log, auth, production Compose profile |

## Tests & linting

```bash
make test-api     # pytest, from a venv with apps/api[dev] installed
make lint-api     # ruff + mypy
make test-appdb   # pytest, from a venv with packages/appdb[dev] installed
make test-web     # tsc + vite build
make lint-web     # eslint
```

Some tests need a real PostgreSQL server reachable: the API's `data_sources` CRUD tests need
`DATABASE_URL`, and `packages/connectors`' Postgres adapter integration tests need the standard
libpq `PGHOST`/`PGPORT`/`PGDATABASE`/`PGUSER`/`PGPASSWORD` variables (skipped automatically if
`PGHOST` isn't set). Against the dev stack's own `appdb` (exposed on `localhost:5432` by
`docker-compose.dev.yml`):

```bash
DATABASE_URL=postgresql+asyncpg://sw:sw@localhost:5432/sw_app pytest apps/api/tests
DATABASE_URL=postgresql+asyncpg://sw:sw@localhost:5432/sw_app pytest packages/orchestrator/tests
PGHOST=localhost PGPORT=5432 PGDATABASE=sw_app PGUSER=sw PGPASSWORD=sw pytest packages/connectors/tests
```

`packages/orchestrator`'s tests call `run_agent`'s and `dispatch_due_agents`'s underlying async
functions directly (no Celery broker needed) against a couple of minimal test-only agents
registered in its `conftest.py` — never the real Phase 3/4 business agents.

CI (`.github/workflows/ci.yml`) runs the same checks, plus these, against a Postgres service
container, on every push/PR.
