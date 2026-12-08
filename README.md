# StriimWatcher Agent Platform

To run, orchestrate and monitor AI agents on top of Striim watcher data.

A modular, multi-agent system that mines [StriimWatcher](https://github.com/daniel-striim/StriimWatcher)
monitoring data (BigQuery or PostgreSQL) for resource, replication-pipeline and connector-health
patterns, explains findings in plain language, and surfaces them through its own UI.

The full design — architecture, data model, agent catalog, wireframes, and the phased
implementation plan this repo follows — lives in the design artifact produced before this code;
ask in the session that built this repo if you need it re-shared.

**Status:** Phases 0–4 are in place.
- **Five agents** watch the deployment: Resource Health, Replication Pipeline, Connector Usage,
  Log & Alert Triage, and the Cross-Table Correlator.
- **The UI** shows live Pipelines, Resources and Connectors views and a Findings screen. Every
  finding can be inspected (evidence, supporting queries) and questioned in plain English.
- **Chat** answers questions about the findings, agents, pipelines, nodes and connectors (summaries,
  root causes, remedies), with the topics chosen per question.
- **Phase 5** (auth, audit log, production profile) is next.

**Documentation**
- [**User guide**](docs/user_guide.md): every screen, with screenshots, and common tasks.
- [**Architecture**](docs/Architecture.md): components, workflows, data model, security model,
  libraries.
- [**AI providers**](docs/ai-providers.md): getting and configuring a model API key.

## Quickstart

```bash
cp .env.example .env
docker compose up -d --build
```

- Web UI: http://localhost:8080
- API: http://localhost:8080/api/v1/healthz (proxied) or http://localhost:8000/api/v1/healthz (direct)
- App database: `localhost:5432`, this machine only (user/password/database from `POSTGRES_*` in
  `.env`). If 5432 is already taken, set `APPDB_HOST_PORT` in `.env` to another port.

## Dev mode (hot reload)

```bash
cp .env.example .env
docker compose -f docker-compose.dev.yml up --build
```

- Web UI (Vite dev server): http://localhost:5173
- API (uvicorn --reload): http://localhost:8000
- App database: `localhost:5432` (user/password/database from `POSTGRES_*` in `.env`). If
  5432 is already taken, set `APPDB_HOST_PORT` in `.env` to another port.

Agents need a data source to read from (Settings → Data sources) and a model to call (Settings →
AI providers) — see [**docs/ai-providers.md**](docs/ai-providers.md) for step-by-step instructions
on getting an API key from each supported provider (Anthropic, OpenAI, Google, Azure OpenAI, or a
local Ollama) and configuring it there.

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
  agents/          BaseAgent interface + registry, the deterministic check framework, the
                    LangGraph tool loop, and sw_agents.builtin (the five shipped agents)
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
| P3 ✅ | Resource Health, Replication Pipeline, Connector Usage agents + core UI screens |
| P4 ✅ | Cross-Table Correlator and Log & Alert Triage agents (LangGraph), insights, follow-up questions |
| P5 | Budgets, audit log, auth, production Compose profile |

## Tests & linting

```bash
make test-api         # pytest, from a venv with apps/api[dev] installed
make lint-api         # ruff + mypy for apps/api
make lint-packages    # ruff + mypy for every packages/* workspace package
make test-appdb       # pytest, from a venv with packages/appdb[dev] installed
make test-agents      # pytest, from a venv with packages/agents[dev] installed
make test-orchestrator  # pytest, from a venv with packages/orchestrator[dev] installed
make test-web         # tsc + vite build
make lint-web         # eslint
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
PGHOST=localhost PGPORT=5432 PGDATABASE=sw_app PGUSER=sw PGPASSWORD=sw pytest packages/agents/tests
```

`packages/orchestrator`'s tests call `run_agent`'s and `dispatch_due_agents`'s underlying async
functions directly (no Celery broker needed) against a couple of minimal test-only agents
registered in its `conftest.py` — never the real business agents. `packages/agents`' Resource
Health tests seed a real `striim_mon_node_cluster`-shaped table and run the actual agent against
it through a real `PostgresAdapter`; only the LLM phrasing call is a double (no API key needed),
used to verify both the happy path and that an LLM failure falls back to plain factual text
instead of losing the finding.

CI (`.github/workflows/ci.yml`) runs the same checks, plus these, against a Postgres service
container, on every push/PR.
