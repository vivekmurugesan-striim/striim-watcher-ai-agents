# Configuring AI Providers

Agents need a model to call. This page walks through getting an API key from each
provider Settings → AI providers supports, and configuring it in the UI.

- [Before you start](#before-you-start)
- [Anthropic (Claude)](#anthropic-claude)
- [OpenAI](#openai)
- [Google (Gemini)](#google-gemini)
- [Azure OpenAI](#azure-openai)
- [Ollama (local, no key needed)](#ollama-local-no-key-needed)
- [Adding it in Settings](#adding-it-in-settings)
- [Making agents actually use it](#making-agents-actually-use-it)
- [Rotating or removing a key](#rotating-or-removing-a-key)
- [Security notes](#security-notes)

## Before you start

Open the app and go to **Settings → AI providers**:

- Full stack (`docker compose up`): http://localhost:8080/settings/ai-providers
- Dev stack (`docker compose -f docker-compose.dev.yml up`): http://localhost:5173/settings/ai-providers

You'll add one provider per account/key you want available. Each one needs:

| Field | What it is |
|---|---|
| Name | Any label you choose — just for your own reference (e.g. `prod-anthropic`) |
| Kind | Anthropic, OpenAI, Google, Azure OpenAI, or Ollama (local) |
| Default model | The model ID agents use unless they override it — provider-specific, see below |
| Base URL | Only needed for Azure OpenAI, a self-hosted Ollama, or an OpenAI-compatible proxy |
| API key | From the provider — Ollama is the only kind that doesn't need one |

## Anthropic (Claude)

1. Go to **[console.anthropic.com](https://console.anthropic.com)** and sign in (or create an account).
2. If this is a new account, add a payment method under **Settings → Billing** — the API won't respond without credit, even for small test calls.
3. Go to **Settings → API Keys** → **Create Key**. Give it a name (e.g. `striimwatcher-agents`) and copy the key immediately — Anthropic only shows it once.
4. In the form:
   - **Kind**: Anthropic
   - **Default model**: a current Claude model ID, e.g. `claude-sonnet-5-5` (check the [models page](https://docs.anthropic.com/en/docs/about-claude/models) for the latest IDs — these change over time)
   - **Base URL**: leave blank
   - **API key**: the key from step 3 (starts with `sk-ant-`)

## OpenAI

1. Go to **[platform.openai.com](https://platform.openai.com)** and sign in.
2. Add a payment method under **Settings → Billing** if you haven't already.
3. Go to **API keys** (left sidebar) → **Create new secret key**. Name it and copy it — it's shown only once.
4. In the form:
   - **Kind**: OpenAI
   - **Default model**: e.g. `gpt-5-mini` (check OpenAI's [models page](https://platform.openai.com/docs/models) for current IDs)
   - **Base URL**: leave blank
   - **API key**: the key from step 3 (starts with `sk-`)

## Google (Gemini)

This uses Google's **AI Studio** API keys (a single key, no service-account JSON) — the simplest path for Gemini. Vertex AI (service-account-based) isn't wired up yet; see the note at the end of this section if you need it.

1. Go to **[aistudio.google.com/apikey](https://aistudio.google.com/apikey)** and sign in with a Google account.
2. Click **Create API key**, choose (or create) a Google Cloud project when prompted, and copy the key.
3. In the form:
   - **Kind**: Google
   - **Default model**: e.g. `gemini-2.5-flash` (check the [Gemini models page](https://ai.google.dev/gemini-api/docs/models) for current IDs)
   - **Base URL**: leave blank
   - **API key**: the key from step 2

> **Vertex AI note:** if your org requires Vertex AI (service-account JSON, project/region config) instead of an AI Studio key, this isn't supported by the current form — it only has a single API-key field. Ask for this to be added if you need it.

## Azure OpenAI

Azure needs a bit more setup than the others, and has one known rough edge — read the note at the end before relying on it.

1. In the [Azure Portal](https://portal.azure.com), create an **Azure OpenAI** resource (search "Azure OpenAI" in the marketplace), or use an existing one.
2. Inside that resource, go to **Model deployments** (or open it in **Azure AI Foundry**) and deploy a model — give the deployment a name, e.g. `gpt-5-mini-prod`. **This deployment name, not the underlying model name, is what you'll use as the model ID.**
3. Back on the resource's **Keys and Endpoint** page, copy **KEY 1** (or KEY 2) and the **Endpoint** URL.
4. In the form:
   - **Kind**: Azure OpenAI
   - **Default model**: the **deployment name** from step 2 (e.g. `gpt-5-mini-prod`), not the base model name
   - **Base URL**: the endpoint from step 3 (e.g. `https://your-resource-name.openai.azure.com/`)
   - **API key**: the key from step 3

> **Known limitation:** Azure's API additionally expects an `api_version` (e.g. `2024-10-21`), which this form doesn't currently have a field for. The underlying client library can pick one up from an `AZURE_API_VERSION` environment variable set on the `api` and `worker` containers — if you hit a version-related error from Azure, that's the likely cause. Full in-UI `api_version` support is a known gap; ask for it to be added if you need Azure regularly.

## Ollama (local, no key needed)

Use this to run a model entirely on your own machine, with nothing sent to any external provider.

1. Install Ollama from **[ollama.com/download](https://ollama.com/download)** and start it.
2. Pull a model, e.g.: `ollama pull llama3.1`
3. Figure out the right **Base URL** for Ollama, reachable from inside the Docker containers:
   - **macOS / Windows (Docker Desktop):** `http://host.docker.internal:11434`
   - **Linux:** `http://172.17.0.1:11434` (the default Docker bridge gateway), or run Ollama with `OLLAMA_HOST=0.0.0.0` and use your machine's LAN IP
   - Plain `http://localhost:11434` will **not** work here — "localhost" inside a container means the container itself, not your machine.
4. In the form:
   - **Kind**: Ollama (local)
   - **Default model**: the model you pulled, e.g. `llama3.1`
   - **Base URL**: from step 3
   - **API key**: leave blank — the field isn't required for Ollama

## Adding it in Settings

1. Go to **Settings → AI providers**.
2. Click **+ Add provider**.
3. Fill in **Name**, **Kind**, **Default model**, **Base URL** (if your kind needs one), and **API key** (if your kind needs one), as covered above.
4. Check **Make this the default provider** if you want agents with no provider of their own to use this one automatically (see below) — only one provider can be default at a time; checking this box unchecks it on any other provider.
5. Click **Save**.

The table immediately shows the new row with the key masked to its last four characters (e.g. `...ab12`) — that's the only place the key is ever shown again; the raw value isn't stored anywhere the UI can display it.

## Making agents actually use it

The Agents screen doesn't yet have a per-agent "pick a provider" control. Right now, an agent uses:

1. Its own `ai_provider_id`, if one has been set directly via the API (`PATCH /api/v1/agents/{key}`), otherwise
2. Whichever provider is marked **default** in Settings → AI providers.

So the simplest way to get an agent running today is to add one provider and check **Make this the default provider** — every agent without an explicit override will pick it up on its next run. The same default/override rule applies to data sources (Settings → Data sources) for which warehouse an agent reads from.

## Rotating or removing a key

There's no in-place "edit" button in the UI yet — rotating a key currently means:

1. **Add provider** → create a new entry with the new key (same Name is fine, e.g. append `-v2`, or just keep the old name if you'll delete the old one first).
2. If the old one was the default, check **Make this the default provider** on the new one.
3. **Delete** the old row (the red **Delete** button on its row).

## Security notes

- API keys are encrypted at rest (the same mechanism used for warehouse credentials) and the raw value is never returned by the API or shown in the UI again after saving — only the masked suffix.
- Nothing here enforces a spend cap yet by default; each agent can be given a `budget_usd` (via the API), which aborts a run if a single completion's cost exceeds it, but there's no cross-run or account-level budget tracking in this phase.
- `APP_SECRET_KEY` (in `.env`) is what the encryption key for all of this is derived from — see the root [README](../README.md) and `packages/appdb/appdb/security.py`'s own checks for why the published default value is refused outside local development.
