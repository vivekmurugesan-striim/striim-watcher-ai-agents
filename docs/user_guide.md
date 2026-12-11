# User guide

StriimWatcher Agent Platform watches a Striim deployment through the monitoring data
[StriimWatcher](https://github.com/daniel-striim/StriimWatcher) writes to BigQuery or PostgreSQL.
A set of agents reads that data on a schedule and raises **findings**, which are problems or
patterns explained in plain English. You review, acknowledge and resolve findings, ask
follow-up questions about any of them, and chat with an assistant about your findings, agents and
deployment.

This guide walks through each screen. For how it works underneath, see
[Architecture](Architecture.md).

- [Getting started](#getting-started)
- [Finding your way around](#finding-your-way-around)
- [Dashboard](#dashboard)
- [Agents](#agents)
- [Pipelines](#pipelines)
- [Resources](#resources)
- [Connectors](#connectors)
- [Findings](#findings)
- [Chat](#chat)
- [Settings → Data sources](#settings--data-sources)
- [Settings → AI providers](#settings--ai-providers)
- [Common tasks](#common-tasks)
- [Troubleshooting](#troubleshooting)
- [Glossary](#glossary)

> The screenshots come from a live test deployment, so the names, counts and findings in them are
> real. The API key in the AI providers screenshot is redacted.

## Getting started

1. **Start the stack**:

   ```bash
   cp .env.example .env
   docker compose up -d --build
   ```

2. **Open the app** at <http://localhost:8080>.
3. **Add a data source** under **Settings → Data sources**. This is the BigQuery dataset or
   PostgreSQL schema where StriimWatcher writes its `striim_mon_*` tables. Use **Test** to check
   the connection and **Tables** to see which monitoring tables it can read.
4. **Add an AI provider** under **Settings → AI providers**. [AI providers](ai-providers.md)
   explains how to get a key from each supported provider.
5. **That's it.** All five agents are registered and enabled automatically. Each runs on its own
   schedule, so findings start appearing within a few minutes. To see results straight away, go
   to **Agents** and click **Run now** on any agent.

StriimWatcher itself must be running and writing to the warehouse. Every screen reflects
StriimWatcher's latest poll (usually every 15 minutes), not the live Striim cluster.

## Finding your way around

The sidebar on the left has eight screens:

| Screen | What it is for |
|---|---|
| **Dashboard** | One-glance health: counts, latency and CPU trends, newest findings, agent status |
| **Agents** | What each agent does, its schedule and run history; run one on demand |
| **Pipelines** | Every Striim application, its status, latency and throughput, with its findings |
| **Resources** | Each Striim node's CPU and memory, cluster memory and disk |
| **Connectors** | Every source and target component, with adapter types and performance |
| **Findings** | Everything the agents have raised: filter, act on, inspect evidence, ask questions |
| **Chat** | Ask questions in plain English about findings, agents, pipelines, nodes and connectors |
| **Settings** | Data sources (the warehouse) and AI providers (the models) |

The badge at the top right of the Dashboard shows whether the browser can reach the API.

## Dashboard

![Dashboard](images/dashboard.png)

**Tiles across the top:**

- **Apps running**: applications in `RUNNING` state, out of all applications in StriimWatcher's
  latest poll. It shows *warehouse unavailable* if the data source can't be read.
- **Critical findings** and **Warnings**: open findings of each severity. The Warnings tile also
  shows how many of them are *insights* from the Cross-Table Correlator.
- **Agents healthy**: enabled agents whose last run succeeded, out of all agents. A hint shows how
  many are failing.

**Trend cards:**

- **End-to-end latency, 24h**: the average and the worst end-to-end latency (LEE) across all
  source→target paths, one point per StriimWatcher poll. The header shows the current values and
  the number of paths. The dashed line marks 5 minutes, the Replication Pipeline agent's default
  latency warning.
- **CPU by node, 24h**: one sparkline per Striim node with its latest CPU %. The dashed line is
  an 80% reference. **Resources →** opens the full node view.

**Lists:**

- **Latest open findings**: the newest findings, most severe first. Click **All findings →** to
  open the Findings screen.
- **Agents**: each agent's last run result and how long ago it ran, with a count of its open
  findings (coloured by the most severe). Click an agent's name to see its open findings.

The Dashboard refreshes itself. Warehouse-backed cards are cached for up to a minute.

## Agents

![Agents](images/agents.png)

There is one card per agent, each with a one-line description of what it watches for. On each
card you can:

- **Enable or pause** the agent with the checkbox on the left. A paused agent keeps its
  findings and history but stops running.
- **See when it runs**: the schedule box reads in plain English (for example *Every 5 minutes*
  or *Every Monday at 06:00 UTC*), with the time until the next run below it. Hover over that
  line for the exact local date and time. A paused agent shows *Paused*.
- **Change the schedule**: click the schedule box (described below).
- **Run now**: start a run immediately, outside the schedule.
- **Details**: see what the agent does (described below).
- **Runs**: show the last five runs.
- **Findings**: open the Findings screen showing only this agent's open findings. The badge on
  the button counts them, coloured by the most severe; hover over it for the breakdown by
  severity.

### Changing an agent's schedule

Click an agent's schedule box to open the schedule editor under the card.

![Schedule editor](images/agent-schedule.png)

1. Under **Run**, pick how often:
   - **Every few minutes**: every 1, 2, 3, 5, 10, 15, 20 or 30 minutes.
   - **Every few hours**: every 1, 2, 3, 4, 6, 8 or 12 hours, at a chosen number of minutes past
     the hour.
   - **Once a day**: at a time of day.
   - **On chosen days of the week**: click the days to toggle them (**Weekdays** picks Monday
     to Friday), then set the time.
   - **Custom (cron expression)**: any five-field cron expression (minute, hour, day of month,
     month, day of week), for schedules the other options can't express, such as
     `*/10 9-17 * * 1-5` (every 10 minutes during business hours on weekdays).
2. Check the **Will run** line, which reads the schedule back in plain English.
3. Click **Save schedule**. The new schedule takes effect within about 15 seconds. If the
   expression isn't valid, the editor says why and nothing is changed. **Cancel** discards the
   draft.

All schedule times are in **UTC**, because that's how the scheduler evaluates them. Next to each
time, the editor shows what it is in your own time zone. The UTC time stays fixed, so its local
reading moves by an hour when your clocks change for daylight saving.

Running an agent more often also means more warehouse queries and more AI calls, which add to
cost. This matters most for the Correlator, which uses the model for its whole run. The other
agents call the model to word their findings.

### Agent details

Click an agent's **name**, or **Details**, to see what it does.

![Agent details](images/agent-details.png)

- **How it works**: step by step, what a single run checks and when it raises a finding.
- **Use of AI**: whether the model decides anything or only explains, and what happens if the
  model call fails.
- **When it runs**: the schedule in plain English, plus any extra trigger (the Correlator also
  runs when other agents raise new alerts).
- **Reads**: the StriimWatcher tables the agent uses. Many of these tables only exist when the
  matching StriimWatcher option is switched on; checks whose table is missing are skipped.
- **Parameters**: every threshold you can tune, with its default. Values you have overridden are
  highlighted. See [Tune an agent's thresholds](#tune-an-agents-thresholds).

**The five agents:**

| Agent | Watches | Runs |
|---|---|---|
| **Resource Health** | Node CPU and free memory; Striim version skew across nodes | every 15 min |
| **Replication Pipeline** | App status (halted/crashed), backpressure, stalled output, end-to-end latency, checkpoints, source/target divergence; StriimWatcher itself going silent | every 5 min |
| **Connector Usage** | Source read lag and freshness, target discards, OJet memory and spill, long-running Oracle transactions | hourly |
| **Log & Alert Triage** | Bursts and never-before-seen ERROR/WARN log lines and Smart Alerts, explained by the model | every 5 min |
| **Cross-Table Correlator** | Relationships across alerts and tables, filed as *insights* | weekly, and when new alerts appear |

### Run history

![Agent runs](images/agent-runs.png)

**Runs** lists the five most recent runs with their status (`running`, `success` or `error`),
their start time and, for failed runs, the reason. Common reasons:

- *No data source / AI provider configured*: add one in Settings.
- *No striim_mon\_\* tables*: the data source points at the wrong dataset or schema.
- Provider errors such as rate limits; see [Troubleshooting](#troubleshooting).

## Pipelines

![Pipelines](images/pipelines.png)

Every Striim application in StriimWatcher's latest poll, read live from the warehouse:

| Column | Meaning |
|---|---|
| Application | `namespace.AppName` |
| Status | Latest app status (`RUNNING`, `CRASH`, `HALT`, `CREATED`, …) |
| Source → Target | Adapter types along the app's paths |
| Max LEE | Worst end-to-end latency across the app's paths |
| Input / Output | Event counts from the latest poll |
| Findings | Open findings for this app (the badge colour shows the worst severity) |

- **Search** narrows the list by name.
- The **filter** switches between *All applications*, *Needs attention* (a problem status,
  backpressured, or with open findings) and *Running*.

### Application drilldown

Click a row to open its details above the list:

![Pipeline detail](images/pipeline-detail.png)

- **Events written per poll, 24h**: how much the app is writing over time. A flat line means
  nothing is being written.
- **End-to-end latency, 24h**, if StriimWatcher reports latency for this app.
- **Open findings** for this app, with the same actions and follow-up questions as on the
  Findings screen.

Click **Close** to collapse it.

## Resources

![Resources](images/resources.png)

- **Node cards**: one per Striim node, showing the Striim version, uptime, a 24-hour CPU
  sparkline with the current value, and a free-memory sparkline. CPU is reported per core, so an
  8-core node can legitimately show up to 800%.
- **Cluster memory and disk**: the latest memory figures (free physical memory, JVM free and used)
  and disk usage per mount, from `striim_mon_system_configuration`. That table doesn't record
  which node a value came from, so these are shown for the cluster as a whole.
- **Findings**: open findings about nodes and the cluster, for example from Resource Health, or
  Log & Alert Triage errors attributed to a node.

## Connectors

![Connectors](images/connectors.png)

- **Sources / Targets by adapter type, last 24h**: which adapters this deployment uses and how
  many components and apps use each one.
- **Component table**: every source and target component, showing its application, role,
  adapter, current events per second, CPU, *read lag* (sources) and *discarded events* (targets),
  and open findings from the Connector Usage agent.

A dash (—) means StriimWatcher didn't report that value. Many connector metrics depend on
optional StriimWatcher settings and on the adapter type.

## Findings

![Findings](images/findings.png)

Everything every agent has raised. Each finding names the agent that raised it (**by
Replication Pipeline Agent**, for example). Click that name to see the rest of that agent's open
findings.

Use the filters at the top:

- **Agent**: *All agents*, or one agent. When one is picked, its description is shown above the
  list.
- **Type**: *Alerts and insights*, *Alerts* or *Insights*.
- **Severity**: *Critical*, *Warning* or *Info*.
- **Status**: *New* (the default), *Open* (new, acknowledged or snoozed, so anything not yet
  resolved), *Acknowledged*, *Snoozed*, *Resolved* or *All statuses*.

**Clear filters** goes back to the default view. The filters are kept in the page address, so a
filtered view can be bookmarked or shared. For example,
`/findings?agent=replication-pipeline&status=open` lists the Replication Pipeline agent's open
findings.

![Findings from one agent](images/findings-by-agent.png)

### Alerts and insights

- **Alerts** describe a condition that is true right now, such as *application not running*.
  They update while the condition persists. **Seen 46×** means 46 runs have seen it, and **last
  5m ago** is the last time it was seen. Alerts **resolve themselves** once a later run no longer
  sees the condition.
- **Insights** (indigo **Insight** badge) are the Cross-Table Correlator's analyses: a likely
  cause, a shared dependency, a timing relationship or a trend that spans several alerts or
  tables. Insights are at most *warning* severity. They **stay open until you resolve them**.

### Acting on a finding

- **Ack**: you've seen it and someone is on it. It stays open.
- **Snooze**: you've deliberately deferred it. It stays open.
- **Resolve**: closes it. An alert that recurs later opens as a new finding.

### Evidence

Click **Evidence** to see what a finding is based on:

![Finding evidence](images/finding-evidence.png)

- **Related findings**: the open alerts this finding explains or relates to.
- **Latest log entry**: for log findings, the most recent matching log line and its stack trace.
- **Supporting queries**: for model-driven findings, each SQL query the agent ran, with its
  purpose, the row count and the first rows it returned. You can check the reasoning yourself
  and re-run the same query in your warehouse.

### Follow-up questions

Click **Ask a follow-up** on any finding to ask about it in plain English, for example *"Has this
happened before?"*, *"Which other apps on this node are affected?"* or *"Since when, and how many
times a day?"*.

![Follow-up questions](images/follow-up.png)

- **How it answers.** The answer is produced in the background, usually within 10–60 seconds,
  and appears automatically. The model gets the finding, its evidence and earlier questions in the
  thread, and it can run read-only queries against the warehouse to check facts.
- **Queries behind this answer** expands to show exactly which queries it ran and what they
  returned.
- **Questions build on each other.** Each new question sees the earlier answers, so you can drill
  down step by step.
- **If a question fails,** a short reason is shown in red, for example the AI provider's rate
  limit. Ask again a little later.

Answers come from a language model. Check them against the supporting queries before acting on
them.

To ask about a finding alongside everything else (other findings, the agents, the pipelines),
click **Discuss in Chat** instead. See [Chat](#chat).

## Chat

![Chat](images/chat.png)

Ask questions in plain English and get answers based on your current data. Use it for:

- **Summaries**: *"Summarize all the open findings"* or *"What changed today?"*
- **Specific questions**: *"Why is admin.MySQL_CDC_Snowflake crashing?"* or *"Which agents
  failed recently, and why?"*
- **Remedies and recommendations**: *"What should I fix first, and how?"* or *"How do I fix
  the Oracle CDC lag?"* Answers give prioritized steps, say which finding each step addresses,
  and say how to confirm the fix worked.

### Choosing what a question is about

**Ask about** under the question box sets which data goes to the model with your question. Tick
one or more topics:

![Choosing topics](images/chat-topics.png)

| Topic | What the model gets |
|---|---|
| **Findings** | Every open finding, plus those resolved in the last 7 days: severity, summary, recommended action, which agent raised it, and when it was first and last seen |
| **Agents** | What each agent does, whether it's enabled, its schedule and next run, its open findings, and its last five runs (status, duration, cost, any error) |
| **Pipelines** | StriimWatcher's latest poll of each application's status and backpressure, and of each source-to-target latency |
| **Resources** | The latest poll of each Striim node's CPU and memory, the apps on each node, and the cluster's memory and disk |
| **Connectors** | The latest poll of each source's rate and lag and each target's rate and discarded events |

At least one topic must be ticked. **Select all** picks every topic. Fewer topics give quicker,
cheaper and more focused answers. Opening an earlier conversation picks up the topics its last
question used.

### Asking about one finding

Click **Discuss in Chat** on any finding, wherever findings are listed (Findings, an
application's drilldown, Resources or Connectors).
Chat opens with that finding attached, shown above the question box. Its full evidence goes to
the model with every question until you remove it with **×**. The suggested questions change to
match, such as *"How do I fix this?"* and *"What's the likely root cause?"*.

### How answers work

- **Answers appear automatically.** Most arrive in 10–30 seconds. A question that needs extra
  warehouse queries can take a minute or more. A timer shows how long it has been working.
- **Answers can run queries.** If the topic data doesn't answer the question (history or trends,
  say), the model can run up to five read-only queries against the warehouse.
  **Queries behind this answer** shows each one and what it returned.
- **What the answer was based on** lists the data that went to the model, for example *Findings:
  4 open, 3 recently resolved*.
- **Each answer shows its estimated cost.** Each question is capped at $0.50.
- **Questions build on each other.** Each question sees the earlier questions and answers in the
  same conversation, so you can drill down step by step. Click **New chat** to start fresh.

Conversations are listed on the left, newest first. Hover over one and click **×** to delete it.

Chat uses the **default** data source and AI provider. Answers come from a language model, so
check them against the data before acting on them.

## Settings → Data sources

![Data sources](images/settings-data-sources.png)

These are the connections to the StriimWatcher monitoring warehouse. StriimWatcher can write
its `striim_mon_*` tables to **BigQuery** or to **PostgreSQL**, and the platform reads either.
You can keep both and switch between them. Click **+ Add data source** and fill in:

| Field | BigQuery | PostgreSQL |
|---|---|---|
| Name | Any unique label, e.g. `prod-bigquery` | Any unique label, e.g. `prod-postgres` |
| Kind | BigQuery | PostgreSQL |
| Connection | **Project ID** (e.g. `my-project-123`) and **Dataset** where StriimWatcher writes (e.g. `striim_watcher_metadata`) | **Host**, **Port**, **Database**, **User**, and the **Schema** holding the tables (`mon` with StriimWatcher's PostgreSQL scripts) |
| Credentials | Service-account key JSON (paste it) | Password |

The connection is tested as soon as you save. Each data source then has these buttons:

- **Test** checks the connection and counts the StriimWatcher tables it can see. The result is
  green with the count, amber if it connected but found no `striim_mon_*` tables (usually the
  wrong dataset or schema), or red with what went wrong, such as a rejected password, an unknown
  host or a deleted service account.
- **Tables** counts the tables the connection can see and lists StriimWatcher's (or all of them,
  if none are StriimWatcher's).
- **Edit** changes the name, connection or credentials. Leave the credential blank to keep the
  stored one; paste a new key or password to replace it. The kind can't change: add a new data
  source instead.
- **Make default** switches every screen, Chat and every agent without its own data source to
  this one. Only one data source is the default at a time. You can also tick **Make this the
  default data source** when adding one.
- **Delete** removes the connection, after you confirm.

**PostgreSQL on the same machine.** The app runs in Docker, where `localhost` is the app's own
container. For a database running on the machine that runs Docker, use `host.docker.internal` as
the host. The compose files map that name to the host on Linux as well as Docker Desktop. The
database must accept connections from Docker's network, so if it listens only on 127.0.0.1 on
Linux, set `listen_addresses` and `pg_hba.conf` to allow the Docker bridge.

**PostgreSQL in another Docker container.** Don't use its container IP (such as `172.17.0.2`):
Docker keeps containers on different networks apart, so the app times out. Attach the database
container to the app's network, then use the container's name as the host and its internal port
(usually 5432):

```bash
docker network ls                      # the app's network is <app folder>_default
docker network connect striim-watcher-ai-agent_default <database-container>
```

Run the `connect` again if the database container is recreated or after `docker compose down`.
Alternatively, if the database container publishes its port, use `host.docker.internal` and the
published port.

**Credentials** are encrypted at rest and never shown again after saving. Use a read-only
account: the platform only ever runs `SELECT` statements and refuses anything else, but
least-privilege credentials are still the right choice. For BigQuery, the service account needs
*BigQuery Data Viewer* on the dataset and *BigQuery Job User* on the project. For PostgreSQL,
a user with `USAGE` on the schema and `SELECT` on its tables is enough:

```sql
CREATE ROLE sw_reader LOGIN PASSWORD '...';
GRANT USAGE ON SCHEMA mon TO sw_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA mon TO sw_reader;
ALTER DEFAULT PRIVILEGES IN SCHEMA mon GRANT SELECT ON TABLES TO sw_reader;
```

## Settings → AI providers

![AI providers](images/settings-ai-providers.png)

These are the model providers agents can use: Anthropic, OpenAI, Google (Gemini), Azure OpenAI
or a local Ollama. Each needs:

- a name;
- a kind;
- a **default model**;
- an **API key** (Ollama doesn't need one);
- a **base URL** for Azure OpenAI, Ollama or a compatible proxy.

Mark one provider as the **default**. API keys are encrypted at rest and shown only as a masked
suffix. Step-by-step setup for each provider is in [AI providers](ai-providers.md).

**Which model to pick:**

- **Resource Health, Replication Pipeline and Connector Usage** only use the model to word
  findings, so a small, cheap model is fine.
- **Log & Alert Triage, Cross-Table Correlator, follow-up questions and Chat** reason over data and
  write SQL. They do noticeably better with a stronger model, and they make several calls per run.
  Free tiers (for example Gemini's 15 requests per minute) can be exhausted; the platform waits
  and retries, but a paid tier is more reliable.

## Common tasks

The Agents screen covers enabling, scheduling and running agents. A few settings can currently
only be changed through the API (`http://localhost:8000/docs` has an interactive form for every
endpoint).

### Tune an agent's thresholds

Open the agent's **Details** to see its parameter names and defaults. Then set only the ones you
want to change, for example raising Resource Health's CPU thresholds for a 16-core node:

```bash
curl -X PATCH http://localhost:8000/api/v1/agents/resource-health \
  -H 'content-type: application/json' \
  -d '{"params": {"cpu_warning_pct": 1200, "cpu_critical_pct": 1500}}'
```

`params` replaces the whole override set, so include every override you want to keep. Overridden
values are highlighted in the agent's details.

### Use a different model (or provider) for one agent

```bash
curl -X PATCH http://localhost:8000/api/v1/agents/cross-table-correlator \
  -H 'content-type: application/json' \
  -d '{"model": "claude-sonnet-5-5", "ai_provider_id": "<provider id>"}'
```

Get provider ids from `GET /api/v1/ai-providers`. Leave out `ai_provider_id` to keep the default
provider and only change the model.

### Cap what one run may spend

```bash
curl -X PATCH http://localhost:8000/api/v1/agents/log-triage \
  -H 'content-type: application/json' \
  -d '{"budget_usd": 0.05}'
```

Once a run reaches its budget, it makes no further model calls:

- Resource Health, Replication Pipeline, Connector Usage and Log & Alert Triage still file their
  findings with factual (un-reworded) text.
- A Cross-Table Correlator run, or a follow-up question, is recorded as an error that names the
  budget.

## Troubleshooting

| Symptom | What to check |
|---|---|
| Dashboard tiles show "…" for a long time | BigQuery can take several seconds on a cold query. If it stays that way, check **Settings → Data sources → Test**. |
| "warehouse unavailable" / screens show an error | The default data source can't be reached, or its credentials were rotated. **Test** it in Settings; the error says what went wrong. |
| *Google doesn't recognize the service account in this key* | The BigQuery service account was deleted or disabled. Create a new key under IAM & Admin → Service accounts and paste it with **Edit**. |
| *Nothing is accepting connections at localhost…* | The PostgreSQL host is `localhost`, which inside Docker is the app's container. Use `host.docker.internal` (or the database's real host name) with **Edit**. |
| *Timed out connecting to 172.x.x.x* | If that's another container's IP, it's on a different Docker network. Attach that container to the app's network and use its name as the host; see [PostgreSQL in another Docker container](#settings--data-sources). |
| *Connected, but … has no StriimWatcher tables* | The dataset or schema is wrong. StriimWatcher's PostgreSQL scripts create the tables in `mon`. |
| A *StriimWatcher has stopped reporting* finding | StriimWatcher hasn't written a poll recently. Every other finding reflects that last poll, so fix StriimWatcher first. |
| An agent's runs all fail with *no AI provider configured* | Add a provider and mark it default, or give the agent its own provider. |
| Chat answers fail with *no data source / no AI provider configured for chat* | Chat always uses the defaults. Mark a data source and an AI provider as default in Settings. |
| Runs, follow-ups or chat answers fail with *rate limit* | The provider's quota was exceeded even after retries. Wait a minute, lower how often the model-heavy agents run, or use a paid tier. |
| An agent shows **not registered** | Its code was removed or renamed. Its history is kept, but it can't run. |
| The UI looks out of date after an upgrade | Reload the page; the app is served with `no-cache`, so one reload picks up the new version. |
| A finding seems wrong | Open **Evidence** to see the data it was based on, or ask a follow-up such as *"Which query shows this?"* |

## Glossary

| Term | Meaning |
|---|---|
| **Poll / batchdate** | StriimWatcher samples the cluster periodically (usually every 15 min). Each sample's rows share a `batchdate`. Agents anchor their windows on the newest batchdate. |
| **LEE** | Lag End-to-End: how long an event takes from source to target. |
| **Backpressure** | A downstream component can't keep up, so Striim slows the upstream. |
| **Checkpoint** | Striim's recovery position for an app. If it isn't advancing, recovery would replay more data. |
| **Smart Alert** | An alert StriimWatcher writes into `striim_mon_log_watcher` with a level like `OJet_MemoryUsageApply:target`. |
| **OJet** | Striim's Oracle reader. Its memory use and spill-to-disk are tracked separately. |
| **Alert** | A finding about a current condition; it resolves itself when the condition clears. |
| **Insight** | A Cross-Table Correlator finding about a relationship or trend; it stays open until resolved. |
