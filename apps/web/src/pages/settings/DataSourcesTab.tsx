import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { apiDelete, apiGet, apiPost, ApiError } from "../../lib/api";
import type {
  DataSource,
  DataSourceCreate,
  DataSourceKind,
  TablesResponse,
  TestConnectionResult,
} from "../../lib/types";

// Mirrors connectors.config_validation's GCP project ID check — catching this
// before submit turns a round trip to a 400 (or, if it slipped past our own
// validation too, a cryptic BigQuery API error) into an inline hint instead.
const PROJECT_ID_PATTERN = /^[a-z][a-z0-9-]{4,28}[a-z0-9]$/;

function validateProjectId(projectId: string): string | null {
  if (PROJECT_ID_PATTERN.test(projectId)) return null;
  const looksLikeDisplayName = projectId !== projectId.toLowerCase();
  const hint = looksLikeDisplayName
    ? " That looks like a project name rather than a project ID — find the real one in IAM & Admin → Settings."
    : "";
  return `'${projectId}' isn't a valid GCP project ID (6-30 lowercase letters, digits or hyphens, starting with a letter).${hint}`;
}

export default function DataSourcesTab() {
  const queryClient = useQueryClient();
  const dataSourcesQuery = useQuery({
    queryKey: ["data-sources"],
    queryFn: () => apiGet<DataSource[]>("/data-sources"),
  });

  const [formOpen, setFormOpen] = useState(false);
  const [kind, setKind] = useState<DataSourceKind>("bigquery");
  const [name, setName] = useState("");
  const [projectId, setProjectId] = useState("");
  const [dataset, setDataset] = useState("");
  const [host, setHost] = useState("");
  const [port, setPort] = useState(5432);
  const [database, setDatabase] = useState("");
  const [user, setUser] = useState("");
  const [schema, setSchema] = useState("mon");
  const [credentials, setCredentials] = useState("");
  const [isDefault, setIsDefault] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  const createMutation = useMutation({
    mutationFn: (payload: DataSourceCreate) => apiPost<DataSource>("/data-sources", payload),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["data-sources"] });
      resetForm();
    },
    onError: (error: unknown) => {
      setFormError(error instanceof ApiError ? error.message : "Failed to create data source");
    },
  });

  const deleteMutation = useMutation({
    mutationFn: (id: string) => apiDelete(`/data-sources/${id}`),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["data-sources"] }),
  });

  function resetForm() {
    setFormOpen(false);
    setName("");
    setProjectId("");
    setDataset("");
    setHost("");
    setPort(5432);
    setDatabase("");
    setUser("");
    setSchema("mon");
    setCredentials("");
    setIsDefault(false);
    setFormError(null);
  }

  function handleSubmit(event: FormEvent) {
    event.preventDefault();
    setFormError(null);

    if (kind === "bigquery") {
      const projectIdError = validateProjectId(projectId);
      if (projectIdError) {
        setFormError(projectIdError);
        return;
      }
    }

    const config = kind === "bigquery" ? { project_id: projectId, dataset } : { host, port, database, user, schema };
    createMutation.mutate({ name, kind, config, credentials, is_default: isDefault });
  }

  return (
    <div>
      <div className="mb-3 flex items-center justify-between">
        <p className="max-w-md text-sm text-slate-500 dark:text-slate-400">
          BigQuery or PostgreSQL connections to a StriimWatcher monitoring warehouse. Credentials
          are encrypted at rest and never shown again after saving.
        </p>
        <button
          onClick={() => setFormOpen((v) => !v)}
          className="shrink-0 rounded-lg bg-slate-900 px-3 py-1.5 text-sm font-medium text-white dark:bg-slate-100 dark:text-slate-900"
        >
          {formOpen ? "Cancel" : "+ Add data source"}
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
                className="w-full rounded-lg border border-slate-200 bg-transparent px-2.5 py-1.5 dark:border-slate-700"
                placeholder="prod-bigquery"
              />
            </label>
            <label className="text-sm">
              <span className="mb-1 block text-slate-500 dark:text-slate-400">Kind</span>
              <select
                value={kind}
                onChange={(e) => setKind(e.target.value as DataSourceKind)}
                className="rounded-lg border border-slate-200 bg-transparent px-2.5 py-1.5 dark:border-slate-700"
              >
                <option value="bigquery">BigQuery</option>
                <option value="postgres">PostgreSQL</option>
              </select>
            </label>
          </div>

          {kind === "bigquery" ? (
            <div className="flex gap-3">
              <label className="flex-1 text-sm">
                <span className="mb-1 block text-slate-500 dark:text-slate-400">
                  Project ID <span className="font-normal text-slate-400">(not the project name)</span>
                </span>
                <input
                  required
                  value={projectId}
                  onChange={(e) => setProjectId(e.target.value)}
                  placeholder="my-project-123"
                  className="w-full rounded-lg border border-slate-200 bg-transparent px-2.5 py-1.5 font-mono text-xs dark:border-slate-700"
                />
              </label>
              <label className="flex-1 text-sm">
                <span className="mb-1 block text-slate-500 dark:text-slate-400">Dataset</span>
                <input
                  required
                  value={dataset}
                  onChange={(e) => setDataset(e.target.value)}
                  placeholder="striim_watcher_metadata"
                  className="w-full rounded-lg border border-slate-200 bg-transparent px-2.5 py-1.5 dark:border-slate-700"
                />
              </label>
            </div>
          ) : (
            <div className="grid grid-cols-2 gap-3">
              <label className="text-sm">
                <span className="mb-1 block text-slate-500 dark:text-slate-400">Host</span>
                <input
                  required
                  value={host}
                  onChange={(e) => setHost(e.target.value)}
                  className="w-full rounded-lg border border-slate-200 bg-transparent px-2.5 py-1.5 dark:border-slate-700"
                />
              </label>
              <label className="text-sm">
                <span className="mb-1 block text-slate-500 dark:text-slate-400">Port</span>
                <input
                  required
                  type="number"
                  value={port}
                  onChange={(e) => setPort(Number(e.target.value))}
                  className="w-full rounded-lg border border-slate-200 bg-transparent px-2.5 py-1.5 dark:border-slate-700"
                />
              </label>
              <label className="text-sm">
                <span className="mb-1 block text-slate-500 dark:text-slate-400">Database</span>
                <input
                  required
                  value={database}
                  onChange={(e) => setDatabase(e.target.value)}
                  className="w-full rounded-lg border border-slate-200 bg-transparent px-2.5 py-1.5 dark:border-slate-700"
                />
              </label>
              <label className="text-sm">
                <span className="mb-1 block text-slate-500 dark:text-slate-400">User</span>
                <input
                  required
                  value={user}
                  onChange={(e) => setUser(e.target.value)}
                  className="w-full rounded-lg border border-slate-200 bg-transparent px-2.5 py-1.5 dark:border-slate-700"
                />
              </label>
              <label className="col-span-2 text-sm">
                <span className="mb-1 block text-slate-500 dark:text-slate-400">
                  Schema (holds the mon.* tables)
                </span>
                <input
                  value={schema}
                  onChange={(e) => setSchema(e.target.value)}
                  className="w-full rounded-lg border border-slate-200 bg-transparent px-2.5 py-1.5 dark:border-slate-700"
                />
              </label>
            </div>
          )}

          <label className="text-sm">
            <span className="mb-1 block text-slate-500 dark:text-slate-400">
              {kind === "bigquery" ? "Service account JSON" : "Password"}
            </span>
            {kind === "bigquery" ? (
              <textarea
                required
                value={credentials}
                onChange={(e) => setCredentials(e.target.value)}
                rows={4}
                placeholder="Paste the service-account key JSON"
                className="w-full rounded-lg border border-slate-200 bg-transparent px-2.5 py-1.5 font-mono text-xs dark:border-slate-700"
              />
            ) : (
              <input
                required
                type="password"
                value={credentials}
                onChange={(e) => setCredentials(e.target.value)}
                className="w-full rounded-lg border border-slate-200 bg-transparent px-2.5 py-1.5 dark:border-slate-700"
              />
            )}
          </label>

          <label className="flex items-center gap-2 text-sm text-slate-600 dark:text-slate-400">
            <input type="checkbox" checked={isDefault} onChange={(e) => setIsDefault(e.target.checked)} />
            Make this the default data source
          </label>

          {formError && <p className="text-sm text-crit">{formError}</p>}

          <div>
            <button
              type="submit"
              disabled={createMutation.isPending}
              className="rounded-lg bg-accent px-3 py-1.5 text-sm font-medium text-white disabled:opacity-50"
            >
              {createMutation.isPending ? "Testing & saving…" : "Save"}
            </button>
          </div>
        </form>
      )}

      {dataSourcesQuery.isLoading && <p className="text-sm text-slate-500">Loading…</p>}
      {dataSourcesQuery.isError && <p className="text-sm text-crit">Failed to load data sources.</p>}
      {dataSourcesQuery.data && dataSourcesQuery.data.length === 0 && !formOpen && (
        <p className="text-sm text-slate-500 dark:text-slate-400">
          No data sources configured yet. Add one to start pointing agents at a StriimWatcher
          warehouse.
        </p>
      )}
      {dataSourcesQuery.data && dataSourcesQuery.data.length > 0 && (
        <div className="overflow-hidden rounded-xl border border-slate-200 dark:border-slate-800">
          <table className="w-full text-sm">
            <thead className="bg-slate-50 text-left text-xs uppercase text-slate-500 dark:bg-slate-900 dark:text-slate-400">
              <tr>
                <th className="px-3 py-2">Name</th>
                <th className="px-3 py-2">Kind</th>
                <th className="px-3 py-2">Detail</th>
                <th className="px-3 py-2" />
              </tr>
            </thead>
            <tbody>
              {dataSourcesQuery.data.map((ds) => (
                <DataSourceRow key={ds.id} dataSource={ds} onDelete={() => deleteMutation.mutate(ds.id)} />
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

function DataSourceRow({ dataSource, onDelete }: { dataSource: DataSource; onDelete: () => void }) {
  const [testResult, setTestResult] = useState<TestConnectionResult | null>(null);
  const [tables, setTables] = useState<string[] | null>(null);

  const testMutation = useMutation({
    mutationFn: () => apiPost<TestConnectionResult>(`/data-sources/${dataSource.id}/test`),
    onSuccess: setTestResult,
    onError: () => setTestResult({ success: false, detail: "request failed" }),
  });

  const tablesMutation = useMutation({
    mutationFn: () => apiGet<TablesResponse>(`/data-sources/${dataSource.id}/tables`),
    onSuccess: (res) => setTables(res.tables),
  });

  const detail =
    dataSource.kind === "bigquery"
      ? `${(dataSource.config as { project_id: string }).project_id} · ${(dataSource.config as { dataset: string }).dataset}`
      : `${(dataSource.config as { host: string }).host} · ${(dataSource.config as { database: string }).database}`;

  return (
    <tr className="border-t border-slate-100 dark:border-slate-800">
      <td className="px-3 py-2 font-medium">
        {dataSource.name}
        {dataSource.is_default && (
          <span className="ml-2 rounded-full bg-good/10 px-2 py-0.5 text-[10px] font-semibold uppercase text-good">
            default
          </span>
        )}
      </td>
      <td className="px-3 py-2 text-slate-500 dark:text-slate-400">{dataSource.kind}</td>
      <td className="px-3 py-2 font-mono text-xs text-slate-500 dark:text-slate-400">
        {detail}
        {testResult && (
          <div className={testResult.success ? "text-good" : "text-crit"}>{testResult.detail}</div>
        )}
        {tables && <div className="text-slate-400">{tables.length} table(s) found</div>}
      </td>
      <td className="px-3 py-2 text-right">
        <button
          onClick={() => testMutation.mutate()}
          disabled={testMutation.isPending}
          className="mr-2 rounded-md border border-slate-200 px-2 py-1 text-xs dark:border-slate-700"
        >
          Test
        </button>
        <button
          onClick={() => tablesMutation.mutate()}
          disabled={tablesMutation.isPending}
          className="mr-2 rounded-md border border-slate-200 px-2 py-1 text-xs dark:border-slate-700"
        >
          Tables
        </button>
        <button onClick={onDelete} className="rounded-md border border-slate-200 px-2 py-1 text-xs text-crit dark:border-slate-700">
          Delete
        </button>
      </td>
    </tr>
  );
}
