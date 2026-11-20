import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { apiDelete, apiGet, apiPost, ApiError } from "../../lib/api";
import type { AIProvider, AIProviderCreate, ProviderKind } from "../../lib/types";

const DEFAULT_MODEL_HINTS: Record<ProviderKind, string> = {
  anthropic: "claude-sonnet-5-5",
  openai: "gpt-5-mini",
  google: "gemini-2.5-flash",
  azure_openai: "gpt-5-mini",
  ollama: "llama3.1",
};

const PROVIDER_LABELS: Record<ProviderKind, string> = {
  anthropic: "Anthropic",
  openai: "OpenAI",
  google: "Google",
  azure_openai: "Azure OpenAI",
  ollama: "Ollama (local)",
};

export default function AiProvidersTab() {
  const queryClient = useQueryClient();
  const providersQuery = useQuery({
    queryKey: ["ai-providers"],
    queryFn: () => apiGet<AIProvider[]>("/ai-providers"),
  });

  const [formOpen, setFormOpen] = useState(false);
  const [kind, setKind] = useState<ProviderKind>("anthropic");
  const [name, setName] = useState("");
  const [defaultModel, setDefaultModel] = useState("");
  const [baseUrl, setBaseUrl] = useState("");
  const [apiKey, setApiKey] = useState("");
  const [isDefault, setIsDefault] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  const createMutation = useMutation({
    mutationFn: (payload: AIProviderCreate) => apiPost<AIProvider>("/ai-providers", payload),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["ai-providers"] });
      resetForm();
    },
    onError: (error: unknown) => {
      setFormError(error instanceof ApiError ? error.message : "Failed to create AI provider");
    },
  });

  const deleteMutation = useMutation({
    mutationFn: (id: string) => apiDelete(`/ai-providers/${id}`),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["ai-providers"] }),
  });

  function resetForm() {
    setFormOpen(false);
    setKind("anthropic");
    setName("");
    setDefaultModel("");
    setBaseUrl("");
    setApiKey("");
    setIsDefault(false);
    setFormError(null);
  }

  function handleSubmit(event: FormEvent) {
    event.preventDefault();
    setFormError(null);
    createMutation.mutate({
      name,
      kind,
      default_model: defaultModel,
      base_url: baseUrl || null,
      api_key: apiKey || null,
      is_default: isDefault,
    });
  }

  return (
    <div>
      <div className="mb-3 flex items-center justify-between">
        <p className="max-w-md text-sm text-slate-500 dark:text-slate-400">
          Model providers agents can be pointed at. API keys are encrypted at rest and shown only
          as a masked suffix after saving.
        </p>
        <button
          onClick={() => setFormOpen((v) => !v)}
          className="shrink-0 rounded-lg bg-slate-900 px-3 py-1.5 text-sm font-medium text-white dark:bg-slate-100 dark:text-slate-900"
        >
          {formOpen ? "Cancel" : "+ Add provider"}
        </button>
      </div>

      {formOpen && (
        <form
          onSubmit={handleSubmit}
          className="mb-5 flex flex-col gap-3 rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900"
        >
          <div className="flex gap-3">
            <label className="flex-1 text-sm">
              <span className="mb-1 block text-slate-500 dark:text-slate-400">Name</span>
              <input
                required
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="prod-anthropic"
                className="w-full rounded-lg border border-slate-200 bg-transparent px-2.5 py-1.5 dark:border-slate-700"
              />
            </label>
            <label className="text-sm">
              <span className="mb-1 block text-slate-500 dark:text-slate-400">Kind</span>
              <select
                value={kind}
                onChange={(e) => setKind(e.target.value as ProviderKind)}
                className="rounded-lg border border-slate-200 bg-transparent px-2.5 py-1.5 dark:border-slate-700"
              >
                {Object.entries(PROVIDER_LABELS).map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </select>
            </label>
          </div>

          <div className="flex gap-3">
            <label className="flex-1 text-sm">
              <span className="mb-1 block text-slate-500 dark:text-slate-400">Default model</span>
              <input
                required
                value={defaultModel}
                onChange={(e) => setDefaultModel(e.target.value)}
                placeholder={DEFAULT_MODEL_HINTS[kind]}
                className="w-full rounded-lg border border-slate-200 bg-transparent px-2.5 py-1.5 font-mono text-xs dark:border-slate-700"
              />
            </label>
            <label className="flex-1 text-sm">
              <span className="mb-1 block text-slate-500 dark:text-slate-400">
                Base URL <span className="font-normal text-slate-400">(optional)</span>
              </span>
              <input
                value={baseUrl}
                onChange={(e) => setBaseUrl(e.target.value)}
                placeholder="https://..."
                className="w-full rounded-lg border border-slate-200 bg-transparent px-2.5 py-1.5 font-mono text-xs dark:border-slate-700"
              />
            </label>
          </div>

          <label className="text-sm">
            <span className="mb-1 block text-slate-500 dark:text-slate-400">
              API key{" "}
              {kind === "ollama" && (
                <span className="font-normal text-slate-400">(usually none needed for local Ollama)</span>
              )}
            </span>
            <input
              required={kind !== "ollama"}
              type="password"
              value={apiKey}
              onChange={(e) => setApiKey(e.target.value)}
              className="w-full rounded-lg border border-slate-200 bg-transparent px-2.5 py-1.5 dark:border-slate-700"
            />
          </label>

          <label className="flex items-center gap-2 text-sm text-slate-600 dark:text-slate-400">
            <input type="checkbox" checked={isDefault} onChange={(e) => setIsDefault(e.target.checked)} />
            Make this the default provider
          </label>

          {formError && <p className="text-sm text-crit">{formError}</p>}

          <div>
            <button
              type="submit"
              disabled={createMutation.isPending}
              className="rounded-lg bg-accent px-3 py-1.5 text-sm font-medium text-white disabled:opacity-50"
            >
              {createMutation.isPending ? "Saving…" : "Save"}
            </button>
          </div>
        </form>
      )}

      {providersQuery.isLoading && <p className="text-sm text-slate-500">Loading…</p>}
      {providersQuery.isError && <p className="text-sm text-crit">Failed to load AI providers.</p>}
      {providersQuery.data && providersQuery.data.length === 0 && !formOpen && (
        <p className="text-sm text-slate-500 dark:text-slate-400">
          No AI providers configured yet. Add one so agents have a model to call.
        </p>
      )}
      {providersQuery.data && providersQuery.data.length > 0 && (
        <div className="overflow-hidden rounded-xl border border-slate-200 dark:border-slate-800">
          <table className="w-full text-sm">
            <thead className="bg-slate-50 text-left text-xs uppercase text-slate-500 dark:bg-slate-900 dark:text-slate-400">
              <tr>
                <th className="px-3 py-2">Name</th>
                <th className="px-3 py-2">Kind</th>
                <th className="px-3 py-2">Default model</th>
                <th className="px-3 py-2">API key</th>
                <th className="px-3 py-2" />
              </tr>
            </thead>
            <tbody>
              {providersQuery.data.map((provider) => (
                <tr key={provider.id} className="border-t border-slate-100 dark:border-slate-800">
                  <td className="px-3 py-2 font-medium">
                    {provider.name}
                    {provider.is_default && (
                      <span className="ml-2 rounded-full bg-good/10 px-2 py-0.5 text-[10px] font-semibold uppercase text-good">
                        default
                      </span>
                    )}
                  </td>
                  <td className="px-3 py-2 text-slate-500 dark:text-slate-400">
                    {PROVIDER_LABELS[provider.kind]}
                  </td>
                  <td className="px-3 py-2 font-mono text-xs text-slate-500 dark:text-slate-400">
                    {provider.default_model}
                  </td>
                  <td className="px-3 py-2 font-mono text-xs text-slate-400">
                    {provider.api_key_masked ?? "— none —"}
                  </td>
                  <td className="px-3 py-2 text-right">
                    <button
                      onClick={() => deleteMutation.mutate(provider.id)}
                      className="rounded-md border border-slate-200 px-2 py-1 text-xs text-crit dark:border-slate-700"
                    >
                      Delete
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
