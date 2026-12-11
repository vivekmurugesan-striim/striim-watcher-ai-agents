import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type FormEvent } from "react";

import { apiDelete, apiGet, apiPatch, apiPost, ApiError } from "../../lib/api";
import type {
  BigQueryConfig,
  DataSource,
  DataSourceCreate,
  DataSourceKind,
  DataSourceUpdate,
  PostgresConfig,
  TablesResponse,
  TestConnectionResult,
} from "../../lib/types";

// Mirrors connectors.config_validation's GCP project ID check — catching this
// before submit turns a round trip to a 400 (or, if it slipped past our own
// validation too, a cryptic BigQuery API error) into an inline hint instead.
const PROJECT_ID_PATTERN = /^[a-z][a-z0-9-]{4,28}[a-z0-9]$/;

/** Hosts that mean "the app's own container" when the app runs in Docker. */
const LOCAL_HOSTS = new Set(["localhost", "127.0.0.1", "::1", "0.0.0.0"]);

const INPUT = "w-full rounded-lg border border-slate-200 bg-transparent px-2.5 py-1.5 dark:border-slate-700";
const SMALL_BUTTON = "rounded-md border border-slate-200 px-2 py-1 text-xs disabled:opacity-50 dark:border-slate-700";

function validateProjectId(projectId: string): string | null {
  if (PROJECT_ID_PATTERN.test(projectId)) return null;
  const looksLikeDisplayName = projectId !== projectId.toLowerCase();
  const hint = looksLikeDisplayName
    ? " That looks like a project name rather than a project ID — find the real one in IAM & Admin → Settings."
    : "";
  return `'${projectId}' isn't a valid GCP project ID (6-30 lowercase letters, digits or hyphens, starting with a letter).${hint}`;
}

function errorMessage(error: unknown, fallback: string): string {
  return error instanceof ApiError || error instanceof Error ? error.message : fallback;
}

export default function DataSourcesTab() {
  const queryClient = useQueryClient();
  const dataSourcesQuery = useQuery({
    queryKey: ["data-sources"],
    queryFn: () => apiGet<DataSource[]>("/data-sources"),
  });
  const [formOpen, setFormOpen] = useState(false);
  // A source that was just added or edited tests its connection straight away.
  const [autoTestId, setAutoTestId] = useState<string | null>(null);

  const deleteMutation = useMutation({
    mutationFn: (id: string) => apiDelete(`/data-sources/${id}`),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["data-sources"] }),
  });
  const defaultMutation = useMutation({
    mutationFn: (id: string) => apiPatch<DataSource>(`/data-sources/${id}`, { is_default: true }),
    // Every screen reads the default data source, so refetch everything.
    onSuccess: () => queryClient.invalidateQueries(),
  });

  const sources = dataSourcesQuery.data ?? [];

  return (
    <div>
      <div className="mb-3 flex items-center justify-between gap-3">
        <p className="max-w-lg text-sm text-slate-500 dark:text-slate-400">
          BigQuery or PostgreSQL connections to a StriimWatcher monitoring warehouse. The{" "}
          <strong className="font-medium">default</strong> one feeds the Pipelines, Resources, Connectors and Chat
          screens and every agent that doesn't have its own. Credentials are encrypted at rest and never shown again
          after saving.
        </p>
        <button
          onClick={() => setFormOpen((v) => !v)}
          className="shrink-0 rounded-lg bg-slate-900 px-3 py-1.5 text-sm font-medium text-white dark:bg-slate-100 dark:text-slate-900"
        >
          {formOpen ? "Cancel" : "+ Add data source"}
        </button>
      </div>

      {formOpen && (
        <div className="mb-5 rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
          <DataSourceForm
            makeDefaultByDefault={sources.length === 0}
            onSaved={(saved) => {
              setFormOpen(false);
              setAutoTestId(saved.id);
            }}
            onCancel={() => setFormOpen(false)}
          />
        </div>
      )}

      {dataSourcesQuery.isLoading && <p className="text-sm text-slate-500">Loading…</p>}
      {dataSourcesQuery.isError && <p className="text-sm text-crit">Failed to load data sources.</p>}
      {dataSourcesQuery.isSuccess && sources.length === 0 && !formOpen && (
        <p className="text-sm text-slate-500 dark:text-slate-400">
          No data sources configured yet. Add one to start pointing agents at a StriimWatcher warehouse.
        </p>
      )}
      {defaultMutation.isError && (
        <p className="mb-2 text-sm text-crit">{errorMessage(defaultMutation.error, "Couldn't change the default.")}</p>
      )}
      {sources.length > 0 && (
        <div className="flex flex-col gap-2">
          {sources.map((ds) => (
            <DataSourceRow
              key={ds.id}
              dataSource={ds}
              autoTest={autoTestId === ds.id}
              onAutoTested={() => setAutoTestId(null)}
              onSaved={(saved) => setAutoTestId(saved.id)}
              onMakeDefault={() => defaultMutation.mutate(ds.id)}
              makingDefault={defaultMutation.isPending && defaultMutation.variables === ds.id}
              onDelete={() => {
                const note = ds.is_default ? " It's the default: screens and agents will have no data source until you pick another." : "";
                if (window.confirm(`Delete data source “${ds.name}”?${note}`)) deleteMutation.mutate(ds.id);
              }}
            />
          ))}
        </div>
      )}
    </div>
  );
}

function describeConnection(ds: DataSource): string {
  if (ds.kind === "bigquery") {
    const c = ds.config as BigQueryConfig;
    return `${c.project_id} · dataset ${c.dataset}`;
  }
  const c = ds.config as PostgresConfig;
  return `${c.host}:${c.port} · ${c.database} · schema ${c.schema}`;
}

function DataSourceRow({
  dataSource,
  autoTest,
  onAutoTested,
  onSaved,
  onMakeDefault,
  makingDefault,
  onDelete,
}: {
  dataSource: DataSource;
  autoTest: boolean;
  onAutoTested: () => void;
  onSaved: (saved: DataSource) => void;
  onMakeDefault: () => void;
  makingDefault: boolean;
  onDelete: () => void;
}) {
  const [editing, setEditing] = useState(false);
  const [tables, setTables] = useState<string[] | null>(null);

  const testMutation = useMutation({
    mutationFn: () => apiPost<TestConnectionResult>(`/data-sources/${dataSource.id}/test`),
  });
  const tablesMutation = useMutation({
    mutationFn: () => apiGet<TablesResponse>(`/data-sources/${dataSource.id}/tables`),
    onSuccess: (res) => setTables(res.tables),
  });

  const { mutate: runTest } = testMutation;
  useEffect(() => {
    if (autoTest) {
      runTest();
      onAutoTested();
    }
  }, [autoTest, runTest, onAutoTested]);

  const result = testMutation.data;
  const striimTables = (tables ?? []).filter((t) => t.split(".").pop()?.toLowerCase().startsWith("striim_mon_"));

  return (
    <div className="rounded-xl border border-slate-200 bg-white px-4 py-3 dark:border-slate-800 dark:bg-slate-900">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-medium">{dataSource.name}</span>
            <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-semibold uppercase text-slate-500 dark:bg-slate-800 dark:text-slate-400">
              {dataSource.kind === "bigquery" ? "BigQuery" : "PostgreSQL"}
            </span>
            {dataSource.is_default && (
              <span className="rounded-full bg-good/10 px-2 py-0.5 text-[10px] font-semibold uppercase text-good">
                default
              </span>
            )}
          </div>
          <div className="mt-0.5 break-all font-mono text-xs text-slate-500 dark:text-slate-400">
            {describeConnection(dataSource)}
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          <button onClick={() => testMutation.mutate()} disabled={testMutation.isPending} className={SMALL_BUTTON}>
            {testMutation.isPending ? "Testing…" : "Test"}
          </button>
          <button onClick={() => tablesMutation.mutate()} disabled={tablesMutation.isPending} className={SMALL_BUTTON}>
            Tables
          </button>
          <button onClick={() => setEditing(!editing)} className={SMALL_BUTTON} aria-expanded={editing}>
            {editing ? "Close" : "Edit"}
          </button>
          {!dataSource.is_default && (
            <button
              onClick={onMakeDefault}
              disabled={makingDefault}
              className={SMALL_BUTTON}
            >
              Make default
            </button>
          )}
          <button onClick={onDelete} className={`${SMALL_BUTTON} text-crit`}>
            Delete
          </button>
        </div>
      </div>

      {testMutation.isError && (
        <p className="mt-2 text-xs text-crit">{errorMessage(testMutation.error, "The test request failed.")}</p>
      )}
      {result && (
        <p
          role="status"
          className={`mt-2 text-xs ${
            !result.success ? "text-crit" : result.striim_tables === 0 ? "text-warn" : "text-good"
          }`}
        >
          {result.detail}
        </p>
      )}
      {tablesMutation.isError && (
        <p className="mt-2 text-xs text-crit">{errorMessage(tablesMutation.error, "Couldn't list tables.")}</p>
      )}
      {tables && (
        <details className="mt-2 text-xs text-slate-500 dark:text-slate-400">
          <summary className="cursor-pointer">
            {tables.length} table{tables.length === 1 ? "" : "s"}, {striimTables.length} of them StriimWatcher's
          </summary>
          <p className="mt-1 break-words font-mono text-[11px]">
            {(striimTables.length > 0 ? striimTables : tables).map((t) => t.split(".").pop()).join(", ") || "(none)"}
          </p>
        </details>
      )}

      {editing && (
        <div className="mt-3 border-t border-slate-100 pt-3 dark:border-slate-800">
          <DataSourceForm
            existing={dataSource}
            onSaved={(saved) => {
              setEditing(false);
              setTables(null);
              testMutation.reset();
              onSaved(saved);
            }}
            onCancel={() => setEditing(false)}
          />
        </div>
      )}
    </div>
  );
}

/** Adds a data source, or edits `existing` (its kind can't change; a blank
 *  credential keeps the stored one). */
function DataSourceForm({
  existing,
  makeDefaultByDefault = false,
  onSaved,
  onCancel,
}: {
  existing?: DataSource;
  makeDefaultByDefault?: boolean;
  onSaved: (saved: DataSource) => void;
  onCancel: () => void;
}) {
  const queryClient = useQueryClient();
  const bq = existing?.kind === "bigquery" ? (existing.config as BigQueryConfig) : null;
  const pg = existing?.kind === "postgres" ? (existing.config as PostgresConfig) : null;

  const [kind, setKind] = useState<DataSourceKind>(existing?.kind ?? "bigquery");
  const [name, setName] = useState(existing?.name ?? "");
  const [projectId, setProjectId] = useState(bq?.project_id ?? "");
  const [dataset, setDataset] = useState(bq?.dataset ?? "");
  const [host, setHost] = useState(pg?.host ?? "");
  const [port, setPort] = useState(pg?.port ?? 5432);
  const [database, setDatabase] = useState(pg?.database ?? "");
  const [user, setUser] = useState(pg?.user ?? "");
  const [schema, setSchema] = useState(pg?.schema ?? "mon");
  const [credentials, setCredentials] = useState("");
  const [isDefault, setIsDefault] = useState(makeDefaultByDefault);
  const [formError, setFormError] = useState<string | null>(null);

  const saveMutation = useMutation({
    mutationFn: (payload: DataSourceCreate | DataSourceUpdate) =>
      existing
        ? apiPatch<DataSource>(`/data-sources/${existing.id}`, payload)
        : apiPost<DataSource>("/data-sources", payload),
    onSuccess: (saved) => {
      // An edited default changes what every screen reads.
      queryClient.invalidateQueries(existing?.is_default ? undefined : { queryKey: ["data-sources"] });
      onSaved(saved);
    },
    onError: (error: unknown) => setFormError(errorMessage(error, "Couldn't save the data source.")),
  });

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
    const config =
      kind === "bigquery"
        ? { project_id: projectId.trim(), dataset: dataset.trim() }
        : { host: host.trim(), port, database: database.trim(), user: user.trim(), schema: schema.trim() };
    if (existing) {
      saveMutation.mutate({ name: name.trim(), config, ...(credentials ? { credentials } : {}) });
    } else {
      saveMutation.mutate({ name: name.trim(), kind, config, credentials, is_default: isDefault });
    }
  }

  const hostIsLocal = LOCAL_HOSTS.has(host.trim().toLowerCase());
  const credentialLabel = kind === "bigquery" ? "Service account key (JSON)" : "Password";

  return (
    <form onSubmit={handleSubmit} className="flex flex-col gap-3">
      <div className="flex flex-wrap gap-3">
        <label className="min-w-[12rem] flex-1 text-sm">
          <span className="mb-1 block text-slate-500 dark:text-slate-400">Name</span>
          <input
            required
            value={name}
            onChange={(e) => setName(e.target.value)}
            className={INPUT}
            placeholder={kind === "bigquery" ? "prod-bigquery" : "prod-postgres"}
          />
        </label>
        <label className="text-sm">
          <span className="mb-1 block text-slate-500 dark:text-slate-400">Kind</span>
          <select
            value={kind}
            onChange={(e) => setKind(e.target.value as DataSourceKind)}
            disabled={existing !== undefined}
            title={existing ? "A data source's kind can't change; add a new one instead" : undefined}
            className="rounded-lg border border-slate-200 bg-transparent px-2.5 py-1.5 disabled:opacity-60 dark:border-slate-700"
          >
            <option value="bigquery">BigQuery</option>
            <option value="postgres">PostgreSQL</option>
          </select>
        </label>
      </div>

      {kind === "bigquery" ? (
        <div className="flex flex-wrap gap-3">
          <label className="min-w-[12rem] flex-1 text-sm">
            <span className="mb-1 block text-slate-500 dark:text-slate-400">
              Project ID <span className="font-normal text-slate-400">(not the project name)</span>
            </span>
            <input
              required
              value={projectId}
              onChange={(e) => setProjectId(e.target.value)}
              placeholder="my-project-123"
              className={`${INPUT} font-mono text-xs`}
            />
          </label>
          <label className="min-w-[12rem] flex-1 text-sm">
            <span className="mb-1 block text-slate-500 dark:text-slate-400">Dataset</span>
            <input
              required
              value={dataset}
              onChange={(e) => setDataset(e.target.value)}
              placeholder="striim_watcher_metadata"
              className={INPUT}
            />
          </label>
        </div>
      ) : (
        <div className="grid gap-3 sm:grid-cols-[1fr_8rem]">
          <label className="text-sm">
            <span className="mb-1 block text-slate-500 dark:text-slate-400">Host</span>
            <input
              required
              value={host}
              onChange={(e) => setHost(e.target.value)}
              placeholder="db.example.com"
              className={INPUT}
            />
            <span className={`mt-1 block text-xs ${hostIsLocal ? "text-warn" : "text-slate-400"}`}>
              {hostIsLocal
                ? "Inside the app's container, localhost is the container itself. For a database on the machine running Docker, use host.docker.internal."
                : "For a database on the machine running Docker, use host.docker.internal."}
            </span>
          </label>
          <label className="text-sm">
            <span className="mb-1 block text-slate-500 dark:text-slate-400">Port</span>
            <input
              required
              type="number"
              min={1}
              max={65535}
              value={port}
              onChange={(e) => setPort(Number(e.target.value))}
              className={INPUT}
            />
          </label>
          <label className="text-sm">
            <span className="mb-1 block text-slate-500 dark:text-slate-400">Database</span>
            <input required value={database} onChange={(e) => setDatabase(e.target.value)} className={INPUT} />
          </label>
          <label className="text-sm">
            <span className="mb-1 block text-slate-500 dark:text-slate-400">User</span>
            <input required value={user} onChange={(e) => setUser(e.target.value)} className={INPUT} />
          </label>
          <label className="text-sm sm:col-span-2">
            <span className="mb-1 block text-slate-500 dark:text-slate-400">Schema</span>
            <input required value={schema} onChange={(e) => setSchema(e.target.value)} className={INPUT} />
            <span className="mt-1 block text-xs text-slate-400">
              The schema holding the striim_mon_* tables. StriimWatcher's PostgreSQL scripts create them in{" "}
              <code>mon</code>. A read-only user is enough.
            </span>
          </label>
        </div>
      )}

      <label className="text-sm">
        <span className="mb-1 block text-slate-500 dark:text-slate-400">
          {credentialLabel}
          {existing && <span className="font-normal text-slate-400"> (leave blank to keep the current one)</span>}
        </span>
        {kind === "bigquery" ? (
          <textarea
            required={!existing}
            value={credentials}
            onChange={(e) => setCredentials(e.target.value)}
            rows={4}
            placeholder={existing ? "Paste a new key to replace the stored one" : "Paste the service-account key JSON"}
            className={`${INPUT} font-mono text-xs`}
          />
        ) : (
          <input
            required={!existing}
            type="password"
            autoComplete="new-password"
            value={credentials}
            onChange={(e) => setCredentials(e.target.value)}
            placeholder={existing ? "••••••••" : undefined}
            className={INPUT}
          />
        )}
      </label>

      {!existing && (
        <label className="flex items-center gap-2 text-sm text-slate-600 dark:text-slate-400">
          <input type="checkbox" checked={isDefault} onChange={(e) => setIsDefault(e.target.checked)} />
          Make this the default data source
        </label>
      )}

      {formError && <p className="text-sm text-crit">{formError}</p>}

      <div className="flex items-center gap-2">
        <button
          type="submit"
          disabled={saveMutation.isPending}
          className="rounded-lg bg-accent px-3 py-1.5 text-sm font-medium text-white disabled:opacity-50"
        >
          {saveMutation.isPending ? "Saving…" : existing ? "Save changes" : "Save"}
        </button>
        <button type="button" onClick={onCancel} className="px-2 text-sm text-slate-500 hover:text-slate-800 dark:hover:text-slate-200">
          Cancel
        </button>
        <span className="text-xs text-slate-400">The connection is tested after saving.</span>
      </div>
    </form>
  );
}
