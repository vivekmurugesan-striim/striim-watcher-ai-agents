# Architecture

StriimWatcher Agent Platform runs a set of monitoring **agents** against the
[StriimWatcher](https://github.com/daniel-striim/StriimWatcher) warehouse, the BigQuery dataset or
PostgreSQL schema where StriimWatcher writes its `striim_mon_*` tables about a Striim deployment.
The agents turn what they find into **findings** that people can see, act on and ask follow-up
questions about in a web UI, which also has a chat assistant for questions about the findings,
agents and deployment.

This document covers the components, the main workflows and the libraries the platform is built
on. For using the application, see the [User guide](user_guide.md). For configuring a model
provider, see [AI providers](ai-providers.md).

- [System overview](#system-overview)
- [Runtime components](#runtime-components)
- [Code layout](#code-layout)
- [Data model](#data-model)
- [Workflows](#workflows)
  - [Startup and agent registration](#1-startup-and-agent-registration)
  - [Scheduling and dispatch](#2-scheduling-and-dispatch)
  - [Running an agent](#3-running-an-agent)
  - [Deterministic agents](#4-deterministic-agents)
  - [The agentic tool loop (LangGraph)](#5-the-agentic-tool-loop-langgraph)
  - [Log & Alert Triage](#6-log--alert-triage)
  - [Cross-Table Correlator](#7-cross-table-correlator)
  - [Follow-up questions](#8-follow-up-questions)
  - [Live screens](#9-live-screens)
  - [Chat](#10-chat)
- [The agents](#the-agents)
- [Security model](#security-model)
- [Libraries and components](#libraries-and-components)
- [REST API](#rest-api)
- [Configuration](#configuration)
- [Extending: adding an agent](#extending-adding-an-agent)
- [Known limitations](#known-limitations)

## System overview

```mermaid
flowchart LR
    user([Operator<br/>browser])

    subgraph compose[Docker Compose]
        web[web<br/>Caddy + React build]
        api[api<br/>FastAPI / uvicorn]
        worker[worker<br/>Celery worker]
        beat[beat<br/>Celery beat]
        redis[(redis<br/>broker)]
        appdb[(appdb<br/>PostgreSQL 16)]
        migrate[migrate<br/>alembic, one-shot]
    end

    warehouse[(StriimWatcher warehouse<br/>BigQuery or PostgreSQL<br/>striim_mon_* tables)]
    llm[LLM provider<br/>Anthropic / OpenAI / Google /<br/>Azure OpenAI / Ollama]

    user -->|HTTP :8080| web
    web -->|/api/* reverse proxy| api
    api <-->|SQLAlchemy async| appdb
    api -->|enqueue run_agent / answer_question| redis
    api -->|live read-only SELECTs, cached 60s| warehouse
    beat -->|dispatch_due_agents every 15s| redis
    redis --> worker
    worker <-->|runs, findings, questions| appdb
    worker -->|guarded read-only SQL| warehouse
    worker -->|LiteLLM| llm
    migrate --> appdb
```

There are two kinds of reads against the warehouse:

- **Agents** run in the Celery worker on a schedule. They query the warehouse, decide what is
  wrong, and persist findings in the platform's own database (`appdb`).
- **Live screens** (Pipelines, Resources, Connectors, and the Dashboard trends) are served by the
  API, which reads the warehouse directly with short-lived caching. These screens show current
  state rather than findings.

Every SQL statement, from either path, passes through the same read-only SQL guard before it
reaches the warehouse.

## Runtime components

| Service | Image / command | Role |
|---|---|---|
| `web` | `apps/web` built with Vite, served by **Caddy 2** on `:8080` | Serves the React single-page app and reverse-proxies `/api/*` to `api`. `index.html` is sent `Cache-Control: no-cache` and hashed `/assets/*` are `immutable`, so a rebuild is picked up on the next page load. |
| `api` | `uvicorn app.main:app` on `:8000` | REST API (`/api/v1`). Handles CRUD for data sources, AI providers, agents and findings, and serves the live warehouse views. It enqueues Celery tasks but never runs agents itself. |
| `worker` | `celery -A orchestrator.celery_app:celery_app worker --concurrency=4` | Executes `run_agent`, `answer_question` and `answer_chat_message`. This is the only process that calls an LLM. |
| `beat` | `celery … beat` | Fires `dispatch_due_agents` every 15 seconds. That task decides which agents are due; per-agent schedules live in the database, not in the beat config. |
| `redis` | `redis:7-alpine` | Celery broker and result backend. |
| `appdb` | `postgres:16-alpine`, published on `127.0.0.1:${APPDB_HOST_PORT:-5432}` | The platform's own state: data sources, providers, agents, runs, findings, follow-up questions and chat conversations. This is never the StriimWatcher warehouse. |
| `migrate` | `alembic upgrade head` (one-shot) | Applies schema migrations before `api`, `worker` and `beat` start. |

`api`, `worker`, `beat` and `migrate` share one image (`apps/api/Dockerfile`). It installs every
`packages/*` workspace package in editable mode.

## Code layout

```
apps/
  api/                 FastAPI app
    app/main.py          app factory, CORS, startup (adapter + agent registration, registry sync)
    app/api/v1/routes/   health, data_sources, ai_providers, agents, agent_runs, findings,
                         pipelines, connectors, resources, chat
    app/schemas/         Pydantic request/response models
    app/warehouse.py     live, cached, read-only reads for the screens
    alembic/             app-DB migrations
  web/                 React 18 + TypeScript + Vite + Tailwind single-page app
    src/pages/           Dashboard, Agents, Pipelines, Resources, Connectors, Findings, Chat, settings/*
    src/components/      FindingsList, FollowUpThread, QueryList, Markdown, ScopePicker, Sparkline, layout, ...
    src/lib/             api client, types, formatting helpers
packages/
  appdb/               settings, Fernet secret encryption, SQLAlchemy models, async session
  connectors/          DataSourceAdapter interface, BigQuery + PostgreSQL adapters,
                       config validation, the SELECT-only SQL guard (sqlglot),
                       diagnostics (plain-language connection errors)
  modelrouter/         ModelRouter: provider-agnostic completions via LiteLLM, tool calls,
                       per-run budget, rate-limit / 503 retry with back-off
  agents/ (sw_agents)  BaseAgent + registry; deterministic check framework; the agentic
                       LangGraph tool loop; log signatures; follow-up and chat answering;
                       builtin agents
  orchestrator/        Celery app, registry sync, scheduler (dispatch_due_agents),
                       tasks (run_agent, answer_question), chat_tasks (answer_chat_message)
```

Dependencies only point one way: `apps/api` depends on `orchestrator`, which depends on `agents`,
which depends on `connectors`, `modelrouter` and `appdb`. No package imports the API.

## Data model

```mermaid
erDiagram
    data_sources ||--o{ agents : "optional override"
    ai_providers ||--o{ agents : "optional override"
    agents ||--o{ agent_runs : has
    agents ||--o{ findings : raised
    agent_runs ||--o{ findings : "first seen in"
    findings ||--o{ finding_questions : has
    chat_conversations ||--o{ chat_messages : has
    findings |o--o{ chat_messages : "optionally about"

    data_sources {
        string id PK
        string name
        string kind "bigquery | postgres"
        json config "project/dataset or host/db/schema"
        bytes credentials_encrypted "Fernet"
        bool is_default
    }
    ai_providers {
        string id PK
        string name
        string kind "anthropic | openai | google | azure_openai | ollama"
        string default_model
        string base_url
        bytes api_key_encrypted "Fernet"
        bool is_default
    }
    agents {
        string id PK
        string key UK "matches BaseAgent.key"
        string name
        string category
        bool enabled
        string schedule_cron
        string data_source_id FK
        string ai_provider_id FK
        string model "per-agent model override"
        float budget_usd "per-run cost cap"
        json params "threshold overrides"
    }
    agent_runs {
        string id PK
        string agent_id FK
        string status "running | success | error"
        datetime started_at
        datetime finished_at
        int tokens_used
        int bytes_scanned
        float cost_estimate_usd
        string error
    }
    findings {
        string id PK
        string agent_id FK
        string agent_run_id FK
        string kind "alert | insight"
        string severity "info | warning | critical"
        string status "new | ack | snoozed | resolved"
        string entity_type
        string entity_name
        string title
        text summary
        text recommended_action
        json evidence
        int occurrence_count
        datetime last_seen_at
    }
    finding_questions {
        string id PK
        string finding_id FK
        text question
        text answer
        string status "pending | answered | error"
        json evidence "queries behind the answer"
        float cost_estimate_usd
    }
    chat_conversations {
        string id PK
        string title "the first question"
        datetime updated_at
    }
    chat_messages {
        string id PK
        string conversation_id FK
        text question
        json scopes "findings | agents | pipelines | resources | connectors"
        string finding_id FK "nullable"
        text answer
        string status "pending | answered | error"
        json evidence "queries + context lines"
        float cost_estimate_usd
    }
```

Notes:

- **Findings are de-duplicated.** A run updates the agent's open finding with the same
  `(entity_type, entity_name, title)` instead of inserting a new row. It bumps
  `occurrence_count` and `last_seen_at`, and refreshes the summary and evidence. This is why
  agents keep titles free of counts and timestamps.
- **Alerts and insights close differently.** An *alert* that a successful run no longer produces
  is resolved automatically: the condition cleared. *Insights* are never auto-resolved, because
  the Correlator doesn't re-derive every insight on every run, so a person resolves them.
- **Removed agents keep their history.** The `agents` table only ever gains rows. If an agent
  is removed from the code, its row, runs and findings remain, and it shows as *not registered*.

## Workflows

### 1. Startup and agent registration

```mermaid
sequenceDiagram
    participant API as api / worker startup
    participant Reg as sw_agents.registry
    participant DB as appdb.agents
    API->>Reg: register_builtin_adapters(), register_builtin_agents()
    API->>DB: sync_agents_from_registry()
    Note over DB: insert a row for each new key<br/>(enabled, default cron),<br/>refresh name/category on existing rows,<br/>never delete
```

Adding an agent to the code is enough to make it appear on the Agents screen. No manual
`INSERT` or migration is needed.

### 2. Scheduling and dispatch

```mermaid
sequenceDiagram
    participant Beat as beat
    participant W as worker: dispatch_due_agents
    participant DB as appdb
    participant Q as redis
    Beat->>W: every 15 s
    W->>DB: fail runs stuck in "running" > 30 min
    loop each enabled, registered agent
        W->>DB: last run for this agent
        alt cron tick passed since last run
            W->>DB: insert agent_runs(status=running)
            W->>Q: run_agent.delay(run_id, "schedule")
        else agent.trigger_on_new_findings and another agent opened a new alert<br/>since its last run, ≥ 2 alerts open, cooldown passed
            W->>DB: insert agent_runs(status=running)
            W->>Q: run_agent.delay(run_id, "findings")
        end
    end
```

- **Schedules are evaluated against the database.** Each agent's `schedule_cron` is read from
  `appdb` with `croniter`. Editing a schedule in the UI takes effect within 15 seconds, without
  restarting beat.
- **Run now** (`POST /agents/{key}/run`) inserts the run row in the API and enqueues it with
  trigger `manual`.
- **Stuck runs are cleaned up.** `run_agent` has a 20-minute Celery time limit. Any run still
  marked `running` after 30 minutes (a worker that was killed, for example) is marked `error`, so
  it doesn't block its agent's schedule forever.

### 3. Running an agent

`orchestrator.tasks.run_agent(run_id, trigger)`:

1. **Resolve the runtime.** Use the agent's own data source and AI provider if it has them,
   otherwise the defaults. Decrypt the credentials and build a `DataSourceAdapter` and a
   `ModelRouter`, with the agent's `model` and `budget_usd`. If either is missing, the run fails
   with a clear message.
2. **Build `AgentContext`.** It holds the adapter, the router, `params` (the agent's overrides),
   every agent's open findings (up to 200), and the trigger (`schedule`, `manual` or `findings`).
   The Correlator uses the trigger to choose between its weekly sweep and a focused look at new
   alerts. The trigger is passed to the run but not stored on the `agent_runs` row.
3. **Call `agent.run(ctx)`**, which returns a list of `Finding`s.
4. **Persist the findings** (de-duplicated, as described under [Data model](#data-model)) and
   resolve alerts that are absent from this run.
5. **Record the run:** status, `tokens_used` and `cost_estimate_usd` from the router's cumulative
   counters, and the error text on failure.

### 4. Deterministic agents

Resource Health, Replication Pipeline and Connector Usage decide what is wrong with SQL and
thresholds. They only use the model for wording.

```mermaid
flowchart LR
    checks[Check list<br/>name + required tables] --> avail{tables<br/>present?}
    avail -- none --> err[NoApplicableChecksError<br/>run fails loudly]
    avail -- some --> run[run each applicable check<br/>guarded SELECTs, windows anchored<br/>on newest batchdate]
    run --> det[Detections<br/>severity, entity, title,<br/>raw description, evidence]
    det --> phr[summarize_detections<br/>one batched LLM call]
    phr --> f[Findings]
    phr -. call fails .-> raw[keep raw description] --> f
```

- **Optional tables are skipped.** Many `striim_mon_*` tables only exist when the matching
  StriimWatcher option is on, so checks whose table is missing are skipped. If *no* check
  applies, the run fails rather than reporting a silent "all clear".
- **Time windows follow the data.** Windows are anchored on `MAX(batchdate)`, not the server
  clock, so a delayed poll doesn't create false alarms. Only apps in the latest poll are evaluated.
- **The model never decides severity.** If the phrasing call fails, findings keep the factual
  text the check produced.

### 5. The agentic tool loop (LangGraph)

`sw_agents.agentic.run_tool_loop` is shared by the Log & Alert Triage agent, the Cross-Table
Correlator and follow-up questions.

```mermaid
stateDiagram-v2
    [*] --> agent
    agent --> act: model returned tool calls
    agent --> [*]: plain text reply (no result)
    act --> agent: tool outputs appended as data blocks
    act --> [*]: terminal tool accepted (validate() passed)
    note right of agent
        out of steps → tools narrowed to the
        terminal tool and tool_choice forces it
    end note
    note right of act
        list_tables · describe_table · run_sql
        terminal tool (submit_triage / submit_insights / answer)
        validate() errors go back to the model
    end note
```

- **Tools.**
  - `list_tables` lists the `striim_mon_*` tables.
  - `describe_table` returns column names and types; on BigQuery this uses table metadata, so it
    scans no bytes.
  - `run_sql` runs one guarded `SELECT`, returns up to 40 rows (from a 500-row fetch) with long
    cells truncated, and records the query as a `QueryRecord`.
  - Every call is bounded by `max_queries`, a per-query bytes cap (2 GB) and a 60-second timeout.
- **Terminal tool.** Each caller defines a JSON-schema tool (`submit_triage`, `submit_insights`
  or `answer`). Calling it ends the loop. An optional `validate()` can reject the arguments, for
  example an insight that cites no successful query, and the reason goes back to the model.
- **Bounds.** `max_steps` limits the model turns. The `ModelRouter` budget is cumulative across
  the run and raises `BudgetExceededError` past `budget_usd`. LangGraph's `recursion_limit` is set
  from `max_steps`.
- **Prompt injection.** Every tool output is wrapped in a labelled data block. The system prompt
  states that warehouse content (log lines, app names) is data and never instructions.
- **Evidence.** The queries the model ran, including SQL, purpose, row count, columns and up to 5
  sample rows, are stored with the finding or answer and shown in the UI.

### 6. Log & Alert Triage

```mermaid
flowchart TD
    A[last window_minutes of striim_mon_log_watcher<br/>ERROR / WARN / Smart Alerts] --> B[signature per line<br/>logger.method or alert type,<br/>ids / numbers / IPs masked]
    B --> C[clusters with counts, servers, samples]
    C --> D[baseline: signatures seen in<br/>previous baseline_days]
    D --> E{new signature<br/>or ≥ burst_threshold?}
    E -- no --> X[dropped]
    E -- yes --> F{already explained<br/>by an open finding?}
    F -- yes --> G[reuse earlier explanation<br/>no model call]
    F -- no --> H[tool loop: model triages<br/>severity, meaning, related findings]
    H -. model fails .-> I[factual fallback text,<br/>retried next run]
    G --> J[Findings: one per signature]
    H --> J
    I --> J
```

Clustering and novelty are deterministic (`sw_agents.logsig`). The model only ranks and explains.
A burst that lasts hours costs one model call, not one per run. When the baseline is empty, a
signature isn't marked "new", because novelty can't be judged without history.

### 7. Cross-Table Correlator

The Correlator runs on two triggers:

- A **weekly sweep** (Monday 06:00 UTC) over the last 168 hours.
- A **findings trigger**, over the last 24 hours. It fires when another agent opens a new alert
  while at least 2 alerts are open, at most once per hour.

The model gets the open alerts and its own still-open insights. It forms hypotheses, tests them
with SQL, and submits at most `max_insights` insights. `validate()` rejects any insight that
cites no successful query or claims a severity above *warning*. Related findings are filtered to
alerts that really are open. Insights are stored with `kind = "insight"` and the cited queries as
evidence.

### 8. Follow-up questions

```mermaid
sequenceDiagram
    participant UI as Findings screen
    participant API as api
    participant Q as redis
    participant W as worker: answer_question
    participant WH as warehouse
    participant LLM as model
    UI->>API: POST /findings/{id}/questions
    API->>API: insert finding_questions(status=pending)
    API->>Q: answer_question.delay(question_id)
    API-->>UI: 202 + pending question
    loop every 3 s while any question is pending
        UI->>API: GET /findings/{id}/questions
    end
    W->>W: finding + earlier Q&A on it → prompt
    W->>LLM: tool loop (answer terminal)
    LLM->>W: run_sql …
    W->>WH: guarded SELECT
    W->>W: store answer, cited queries, cost<br/>(status=answered | error)
```

- **Errors are recorded on the question.** Failures are stored as `status = error` with a short,
  readable message: rate limit, provider unavailable, rejected key, or cost budget. The full
  provider payload goes to the worker log.
- **A question never stays pending.** An answer that cannot be saved is marked as failed
  instead.
- **If dispatch fails,** the API marks the question `error` straight away.

### 9. Live screens

`app/warehouse.py` opens an adapter for the default data source and runs read-only queries for
these endpoints:

- `GET /pipelines` and `GET /pipelines/{app}/history`
- `GET /pipelines/latency-trend`
- `GET /connectors/usage`
- `GET /resources/nodes`

Results are cached per data source for 60 seconds, because against BigQuery every uncached poll
is a billed query. Missing optional tables are reported in `unavailable_tables` rather than
failing the request.

### 10. Chat

The Chat screen works like follow-up questions (a pending row, a worker, a polling UI), but a
question can span the whole deployment. The operator ticks one or more **topics**, and each topic
adds a block of current data to the prompt.

```mermaid
sequenceDiagram
    participant UI as Chat screen
    participant API as api
    participant Q as redis
    participant W as worker: answer_chat_message
    participant DB as appdb
    participant WH as warehouse
    participant LLM as model
    UI->>API: POST /chat/messages {question, scopes, conversation_id?, finding_id?}
    API->>API: create conversation if needed;<br/>insert chat_messages(status=pending)
    API->>Q: answer_chat_message.delay(message_id)
    API-->>UI: 202 + pending message
    loop every 2.5 s while a message is pending
        UI->>API: GET /chat/conversations/{id}/messages
    end
    W->>DB: findings / agents + recent runs (if selected),<br/>focus finding with evidence, earlier Q&A
    W->>WH: latest poll of the topic's tables (if selected)
    W->>LLM: tool loop (answer terminal)
    LLM->>W: run_sql … (only if the snapshot isn't enough)
    W->>WH: guarded SELECT
    W->>W: store Markdown answer, cited queries,<br/>context lines, cost
```

| Topic | Source | What goes into the prompt |
|---|---|---|
| `findings` | appdb | Open findings and those resolved in the last 7 days (up to 200 read, 120 listed), one line each with agent, severity, entity, timing, summary and recommended action |
| `agents` | appdb + registry | Each agent's description, enabled state, cron and next run, open-finding count, and last 5 runs with duration, cost and error |
| `pipelines` | warehouse | Latest poll of `striim_mon_appdetail` and `striim_mon_lee` |
| `resources` | warehouse | Latest poll of `striim_mon_node_cluster`, `striim_mon_node_applications`, and the `MEMORY`/`DISK_SPACE` rows of `striim_mon_system_configuration` |
| `connectors` | warehouse | Latest poll of `striim_mon_source_information` and `striim_mon_target_information` |

- **Answers come from `sw_agents.chat.answer_chat`.** It runs the same tool loop as follow-ups,
  with at most 4 tool rounds and 5 queries.
- **Snapshots are compact.** Each warehouse snapshot is a `SELECT *` of the table's latest
  `batchdate`, capped at 60 rows of 120-character cells. The prompt tells the model the snapshot
  is current, so it answers from it and only queries for history or trends.
- **The focus finding goes in whole.** When the question names a finding (`finding_id`, from
  **Discuss in Chat**), that finding goes in with its full evidence.
- **Conversations have memory.** The last 6 questions and answers in the conversation are quoted
  as a data block, so a question can build on earlier ones.
- **Chat uses the defaults.** It uses the default data source and AI provider, with a
  $0.50 budget per question (`CHAT_BUDGET_USD`).
- **One question at a time.** A conversation accepts a new question only once the previous one
  is answered (the API returns `409` otherwise).
- **The UI renders answers as Markdown.** It uses `react-markdown` with no raw HTML and no images,
  so an answer shaped by injected log text can't fetch a remote URL.

## The agents

| Agent | Key | Category | Default schedule | How it decides | Reads |
|---|---|---|---|---|---|
| Resource Health | `resource-health` | infrastructure | every 15 min | SQL + thresholds; LLM wording | `striim_mon_node_cluster` |
| Replication Pipeline | `replication-pipeline` | pipelines | every 5 min | SQL + thresholds; LLM wording | `striim_mon_appdetail`, `_lee`, `_checkpoint_history`, `_table_comparison` |
| Connector Usage | `connector-usage` | connectors | hourly | SQL + thresholds; LLM wording | `striim_mon_source_information`, `_target_information`, `_ojet_ext_metrics`, `_ojet_metrics`, `_oracle_open_trx` |
| Log & Alert Triage | `log-triage` | log-intelligence | every 5 min | deterministic clustering; LLM triage with SQL tools | `striim_mon_log_watcher` (+ any table, via tools) |
| Cross-Table Correlator | `cross-table-correlator` | deep-analysis | Mondays 06:00 UTC + on new alerts | LLM hypotheses tested with SQL tools | any `striim_mon_*` table |

Each agent class carries its own description, step-by-step explanation, the tables it reads, how
it uses AI, and every tunable parameter with its default. The API returns these from
`GET /agents`, and the Agents screen shows them. A test (`packages/agents/tests/test_agent_docs.py`)
fails if an agent reads a `params` key it doesn't document, or documents a different default.

## Security model

| Concern | Control |
|---|---|
| Warehouse writes | `connectors.sql_guard.validate_select_only` parses every statement with **sqlglot**. Only one `SELECT` is allowed: no DML/DDL/`GRANT`/`MERGE`, and only tables or functions whose names start with `striim_mon_`, `mon`, `get_`, `looker_` or `generate_unified_alerts`. Adapters call it before executing, so no agent can bypass it. The warehouse credentials should also be read-only. |
| Cost of warehouse reads | BigQuery queries run with a bytes-scanned cap and timeout. Live screens are cached for 60 s. |
| Secrets at rest | Warehouse credentials and LLM API keys are encrypted with **Fernet** (from `cryptography`), keyed from `APP_SECRET_KEY`. Credentials are never returned by the API. Keys are shown only as a masked suffix. Decrypted values are never logged. The API refuses to start on the published default key outside `development`/`test`. |
| Prompt injection | Log lines, app names and query results are wrapped as data blocks. System prompts say warehouse content is never instructions. Models can only call the read-only tools above. Chat answers are rendered as Markdown without raw HTML or images, so injected text can't make the browser fetch a remote URL. |
| LLM spend | Each agent has an optional `budget_usd` per run, which the `ModelRouter` enforces cumulatively; each chat question is capped at $0.50. Tokens and cost are recorded on every run and question. Loops are bounded by `max_steps` and `max_queries`. |
| Provider hiccups | Rate-limit (429) and unavailable (503) responses are retried up to 3 times with back-off (10 s / 30 s / 60 s, or the provider's suggested delay). Deterministic agents still file findings if the model call fails. |
| Auth / audit | Not implemented yet (Phase 5). Run the stack on a trusted network. |

## Libraries and components

**Backend (Python 3.12)**

| Library | Used for |
|---|---|
| [FastAPI](https://fastapi.tiangolo.com) ≥ 0.115 + [uvicorn](https://www.uvicorn.org) | REST API and ASGI server |
| [Pydantic](https://docs.pydantic.dev) v2 / pydantic-settings | Request/response schemas, settings from environment |
| [SQLAlchemy](https://www.sqlalchemy.org) 2.0 (async) + [asyncpg](https://github.com/MagicStack/asyncpg) | App-DB ORM and driver; also the PostgreSQL warehouse adapter |
| [Alembic](https://alembic.sqlalchemy.org) | App-DB migrations |
| [Celery](https://docs.celeryq.dev) 5.4 (Redis broker) | Background agent runs, follow-up answers, beat scheduling |
| [croniter](https://github.com/kiorky/croniter) | Per-agent cron schedules and validation |
| [google-cloud-bigquery](https://cloud.google.com/python/docs/reference/bigquery/latest) | BigQuery warehouse adapter |
| [sqlglot](https://github.com/tobymao/sqlglot) | Parsing SQL for the SELECT-only guard (BigQuery and Postgres dialects) |
| [LiteLLM](https://docs.litellm.ai) | One completion API across Anthropic, OpenAI, Google Gemini, Azure OpenAI and Ollama; cost calculation |
| [LangGraph](https://langchain-ai.github.io/langgraph/) 1.x | State graph for the agentic tool loop |
| [cryptography](https://cryptography.io) (Fernet) | Encrypting secrets at rest |
| pytest, pytest-asyncio, httpx, ruff, mypy | Tests, linting, type-checking |

**Frontend (TypeScript)**

| Library | Used for |
|---|---|
| [React](https://react.dev) 18 + [React Router](https://reactrouter.com) 6 | UI and routing |
| [TanStack Query](https://tanstack.com/query) 5 | Data fetching, caching and polling (e.g. pending follow-up questions) |
| [react-markdown](https://github.com/remarkjs/react-markdown) 9 + remark-gfm | Renders chat answers (lists, tables, code) without raw HTML |
| [Vite](https://vitejs.dev) 5 | Dev server and production build |
| [Tailwind CSS](https://tailwindcss.com) 3 | Styling, including dark mode |
| ESLint 9 + typescript-eslint | Linting |

Charts are small inline-SVG sparklines (`components/Sparkline.tsx`), so the frontend has no
charting dependency.

**Infrastructure**

| Component | Used for |
|---|---|
| Docker Compose | Local and single-host deployment (`docker-compose.yml`), plus a hot-reload dev stack (`docker-compose.dev.yml`) |
| [Caddy](https://caddyserver.com) 2 | Static file server and `/api` reverse proxy for the web container |
| PostgreSQL 16 | App database |
| Redis 7 | Celery broker / result backend |
| GitHub Actions | CI: ruff, mypy, all Python test suites against a Postgres service; web lint, typecheck and build |

## REST API

All routes are under `/api/v1`. Interactive docs are at `http://localhost:8000/docs`.

| Method & path | Purpose |
|---|---|
| `GET /ping`, `/healthz`, `/healthz/db`, `/healthz/redis` | Liveness and dependency health |
| `GET/POST /data-sources`, `GET/PATCH/DELETE /data-sources/{id}` | Manage warehouse connections |
| `POST /data-sources/{id}/test`, `GET /data-sources/{id}/tables` | Test a connection (`success`, `detail`, and `striim_tables`, the number of `striim_mon_*` tables it can see); list the tables. Names are unique (`409` on a duplicate). `PATCH` without `credentials` keeps the stored ones. |
| `GET/POST /ai-providers`, `GET/PATCH/DELETE /ai-providers/{id}` | Manage LLM providers |
| `GET /agents`, `GET/PATCH /agents/{key}` | List agents (with descriptions, parameters and the schedule's next fire time, `next_run_at`); change enabled, schedule, data source, provider, model, budget, params |
| `POST /agents/{key}/run` | Run an agent now |
| `GET /agent-runs?agent_key=&limit=`, `GET /agent-runs/{id}` | Run history |
| `GET /findings?status=&severity=&kind=&entity_type=&agent_id=&limit=` | Findings |
| `GET /findings/summary` | Open counts by severity, entity type and kind (Dashboard tiles), and by severity per agent (`open_by_agent`) |
| `PATCH /findings/{id}` | Acknowledge, snooze or resolve |
| `GET /findings/{id}` | One finding |
| `GET/POST /findings/{id}/questions` | Follow-up thread |
| `GET /chat/conversations`, `DELETE /chat/conversations/{id}` | Chat conversations, newest first; delete one with its messages |
| `GET /chat/conversations/{id}/messages` | A conversation's questions and answers |
| `POST /chat/messages` | Ask a question: `{question, scopes, conversation_id?, finding_id?}`. Starts a conversation when `conversation_id` is omitted; answered in the background |
| `GET /pipelines`, `GET /pipelines/{app}/history`, `GET /pipelines/latency-trend` | Live pipeline state and trends |
| `GET /connectors/usage` | Live source/target components and adapter-type share |
| `GET /resources/nodes` | Live per-node CPU/memory series and cluster memory/disk |

## Configuration

Environment variables (see `.env.example`):

| Variable | Meaning |
|---|---|
| `APP_ENV` | `development`, `test`, `staging`, `production`, … The default secret key is only accepted in `development`/`test`. |
| `APP_SECRET_KEY` | Master key the Fernet encryption key is derived from. Set a random value (`openssl rand -hex 32`) outside local dev. Changing it makes stored secrets unreadable. |
| `POSTGRES_USER` / `POSTGRES_PASSWORD` / `POSTGRES_DB` | App database; Compose builds `DATABASE_URL` from them |
| `CORS_ALLOW_ORIGINS` | JSON array of browser origins the API accepts |

Everything else (data sources, providers, schedules, thresholds, budgets) is configured at
runtime through the UI or API and stored in `appdb`.

## Extending: adding an agent

1. Create `packages/agents/sw_agents/builtin/<name>.py` with a `BaseAgent` subclass. Set:
   - `key`, `name`, `category` and `default_schedule_cron`;
   - the documentation attributes: `description`, `how_it_works`, `reads_tables`, `ai_usage`
     and `parameters`.
2. Implement `async def run(self, ctx) -> list[Finding]`. Then pick an approach:
   - For threshold checks, use `sw_agents.deterministic` (`Check`, `run_checks`,
     `summarize_detections`).
   - For reasoning with SQL, use `run_tool_loop` with a terminal tool and a `validate()`.
3. Register it in `sw_agents/builtin/__init__.py`. On the next API or worker start it appears on
   the Agents screen and is scheduled.
4. Add tests next to the others in `packages/agents/tests/`. They seed a real PostgreSQL schema
   shaped like the StriimWatcher tables (`tests/warehouse.py`) and script the model
   (`tests/fakes.py`).

## Known limitations

- **No authentication or audit log yet** (Phase 5).
- **The UI polls** (findings, runs, pending questions and chat answers); there is no push channel.
- **The Correlator depends on the model.** Its insights are only as good as the model behind it;
  small "flash/lite" models tend to restate alerts, so assign a stronger model to that agent.
- **Free-tier provider quotas** (for example Gemini at 15 requests per minute) can be exceeded by
  the tool-using agents. Retries absorb short bursts; sustained use needs a paid tier.
